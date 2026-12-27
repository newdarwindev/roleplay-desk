"""Convert an explicit offline-library review into free-form practice evidence."""

import base64
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from functools import lru_cache

from scripts import practice_history as history
from scripts.practice_report import daily
from src.practice_library import CHANGE_LABELS, number, require

SESSION = re.compile(r"library-[0-9a-f]{32}")
QUESTION = re.compile(r"q([1-9][0-9]{0,8})(?:-follow-([12]))?")

# Both review entry points require an unchanged event from the library form.
# Keep take history, transcripts, ratings and timing intervals out of the list.
SAVED_EVENTS = """
    SELECT s.session_id, s.signature, s.scenario_id, s.timezone, c.input_id, c.day,
           c.event_id, c.kind, c.requested_at, c.reason, c.old_revision, r.source_ref
    FROM current_sessions s JOIN change_events c USING(input_id)
    JOIN question_revisions r ON r.input_id=c.input_id
      AND r.question_id=c.question_id AND r.revision_id=c.old_revision
    WHERE s.mode='practice' AND s.revision=1 AND s.session_id LIKE 'library-%'
      AND c.event_id=c.question_id AND r.kind='free-form'
      AND (c.new_revision='requested' OR c.kind='scrap')
"""


def question_rubric(entry, index, qid):
    rubric = entry["questions"][index]["rubric"]
    return (
        "rubric-"
        + history.fingerprint([entry["id"], entry["revision"], qid, rubric])[:57]
    )


def _turn(entry, turn):
    history.fields(
        turn, "index part at answered_at disposition change", "rubric_result"
    )
    index, part = number(turn, "index", 0), number(turn, "part", 0)
    require(index < len(entry["questions"]) and part <= 2, "Unknown practice question.")
    qid = f"q{index + 1}" + (f"-follow-{part}" if part else "")
    version = f"r{entry['revision']}"
    source = f"library/{entry['id']}/{version}/{qid}"
    rubric_result = turn.get("rubric_result")
    rubric_version = None
    if "rubric_result" in turn:
        require(
            isinstance(rubric_result, str)
            and rubric_result in ("met", "partial", "unmet"),
            "Choose met, partial or unmet for the agreed rubric.",
        )
        require(
            turn["answered_at"] is not None
            and turn["disposition"] in ("keep", "revise"),
            "A rubric rating needs an answered, retained question.",
        )
        rubric_version = question_rubric(entry, index, qid)

    def revision(identifier, ref):
        row = {"revision_id": identifier, "kind": "free-form", "source_ref": ref}
        if identifier == version and rubric_version:
            row["rubric_version"] = rubric_version
        return row

    question = {
        "question_id": qid,
        "at": turn["at"],
        "disposition": turn["disposition"],
        "revisions": [revision(version, source)],
        "attempts": [],
        "changes": [],
    }
    if turn["answered_at"] is not None:
        attempt = {"attempt_id": qid, "revision_id": version, "at": turn["answered_at"]}
        if rubric_version:
            attempt["rubric_result"] = rubric_result
        question["attempts"].append(attempt)
    change = turn["change"]
    if change is not None:
        history.fields(change, "kind at reason")
        scrap = change["kind"] == "scrap"
        require(
            turn["disposition"] == ("scrap" if scrap else "revise"),
            "The decision must match the requested change.",
        )
        # A request is an annotated proposal, never a new approved library edition.
        if not scrap:
            question["revisions"].append(revision("requested", source + "/request"))
        question["changes"].append(
            dict(
                change,
                event_id=qid,
                old_revision=version,
                new_revision=None if scrap else "requested",
            )
        )
    return question


def save(library, data):
    """Accept only the in-tab form. No take paths, speech, answers or corrections."""
    history.fields(
        data,
        "id revision session_id timezone started_at stopped_at timing_reviewed intervals turns",
    )
    require(
        isinstance(data["session_id"], str) and SESSION.fullmatch(data["session_id"]),
        "Invalid practice library session.",
    )
    entry = library.scenario(data)
    turns = data["turns"]
    require(isinstance(turns, list) and turns, "Review at least one question.")
    record = dict(data, mode="practice", scenario_id=entry["id"])
    del record["id"], record["revision"], record["turns"]
    record["questions"] = [_turn(entry, turn) for turn in turns]
    try:
        reviewed = history.prepare(record)
    except (TypeError, OverflowError) as error:
        raise ValueError("Check the dates and timing intervals.") from error
    # Split at local midnight in the same way as CLI imports. Open the last
    # date with actual session time, even for a stop exactly at midnight.
    day = date.fromisoformat(reviewed[1]["session_days"][-1]["day"])
    path, _ = daily(library.path.parent / "Reports", day, reviewed=reviewed)
    return _preview(path)


def _preview(path):
    return {"pdf": path.name, "content": base64.b64encode(path.read_bytes()).decode()}


def _target(row):
    version, qid = row["old_revision"], row["event_id"]
    match = QUESTION.fullmatch(qid)
    if (
        SESSION.fullmatch(row["session_id"])
        and match
        and re.fullmatch(r"r[1-9][0-9]{0,17}", version)
        and row["source_ref"] == f"library/{row['scenario_id']}/{version}/{qid}"
        and row["kind"] in CHANGE_LABELS
    ):
        return int(version[1:]), int(match[1]) - 1, int(match[2] or 0)


def _exported_reviews(db, day):
    # A restored report history may predate the local copy of the queue.
    # Never offer an already reviewed event as a fresh request in that case.
    report = db.execute(
        """SELECT metrics_json FROM daily_reports WHERE day=?
           ORDER BY report_revision DESC LIMIT 1""",
        (day,),
    ).fetchone()
    if not report:
        return set()
    changes = json.loads(report[0]).get("evidence", {}).get("changes", [])
    return {(c["input_id"], c["event_id"]) for c in changes if c.get("review")}


def saved_changes(library, data):
    """Show unqueued requests for one report date, reading both stores without writes."""
    history.fields(data, "", "day")
    day = data.get("day")
    if "day" in data:
        require(
            isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day),
            "Choose a report date.",
        )
        date.fromisoformat(day)
    result = {"days": [], "day": day, "items": []}
    path = library.path.parent / "Reports" / "practice.sqlite3"
    if not path.is_file():
        return result
    require(
        not path.is_symlink()
        and not path.parent.is_symlink()
        and not path.parent.stat().st_mode & 0o077,
        "Use the original local practice history.",
    )
    with (
        closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db,
        library.connection() as catalog,
    ):
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        catalog.execute("BEGIN")
        require(
            db.execute("PRAGMA user_version").fetchone()[0] == 1,
            "Unsupported practice history version.",
        )
        sent = set(
            map(
                tuple,
                catalog.execute("SELECT session_id, event_id FROM report_requests"),
            )
        )
        available = set(
            map(tuple, catalog.execute("SELECT id, revision FROM revisions"))
        )

        @lru_cache(maxsize=8)
        def edition(scenario, revision):
            return library.lookup(catalog, {"id": scenario, "revision": revision})

        last_day = None
        for row in db.execute(
            SAVED_EVENTS
            + " ORDER BY c.day DESC, c.requested_at DESC, c.input_id DESC, c.event_id"
        ):
            if (row["session_id"], row["event_id"]) in sent:
                continue
            target = _target(row)
            if not target or (row["scenario_id"], target[0]) not in available:
                continue
            if row["day"] != last_day:
                last_day = row["day"]
                exported = _exported_reviews(db, last_day)
            if (row["input_id"], row["event_id"]) in exported:
                continue
            revision, index, part = target
            entry = edition(row["scenario_id"], revision)
            if index >= len(entry["questions"]):
                continue
            if not result["days"] or result["days"][-1] != last_day:
                result["days"].append(last_day)
            if result["day"] is None:
                result["day"] = last_day
            if last_day != result["day"]:
                continue
            question = entry["questions"][index]
            turn = question if not part else question["followUps"][part - 1]
            stamp = datetime.fromisoformat(row["requested_at"]).astimezone(
                history.zone_for(row["timezone"])
            )
            result["items"].append(
                {
                    "session_id": row["session_id"],
                    "question_id": row["event_id"],
                    "scenario": entry["id"],
                    "revision": revision,
                    "index": index,
                    "part": part,
                    "time": stamp.strftime("%H:%M:%S %Z"),
                    "request": CHANGE_LABELS[row["kind"]],
                    "question": turn["prompt"],
                    "reason": row["reason"],
                }
            )
    return result


def send_change(library, data):
    """Queue only the original saved event, never a browser-supplied edit or reason."""
    history.fields(data, "session_id question_id")
    session, qid = data["session_id"], data["question_id"]
    require(
        isinstance(session, str) and SESSION.fullmatch(session),
        "Choose a saved library session.",
    )
    require(
        isinstance(qid, str) and QUESTION.fullmatch(qid), "Choose a saved question."
    )
    directory = library.path.parent / "Reports"
    require((directory / "practice.sqlite3").is_file(), "Save the report first.")
    # Hold the history transaction until the idempotent queue insert commits.
    # A correction cannot replace the reviewed evidence during this operation.
    with history.database(directory) as db:
        row = db.execute(
            SAVED_EVENTS + " AND s.session_id=? AND c.event_id=?",
            (session, qid),
        ).fetchone()
        require(row, "Choose a request from an unchanged library report.")
        target = _target(row)
        require(target, "This request does not match a library question.")
        exported = (row["input_id"], qid) in _exported_reviews(db, row["day"])
        return library.queue_change(row, *target, already_exported=exported)


def refresh(library, data):
    """Re-export only the date of a particular saved request in this library."""
    history.fields(data, "suggestion")
    with library.connection() as db:
        link = db.execute(
            "SELECT session_id, signature, event_id FROM report_requests WHERE suggestion=?",
            (number(data, "suggestion"),),
        ).fetchone()
    root = library.path.parent / "Reports"
    require(
        link and (root / "practice.sqlite3").is_file(),
        "Choose a linked practice request.",
    )
    path, _ = daily(root, source_event=tuple(link))
    return _preview(path)
