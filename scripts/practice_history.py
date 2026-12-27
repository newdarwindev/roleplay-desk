"""Verified practice snapshots and append-only local reporting history."""

import hashlib
import json
import math
import os
import re
import sqlite3
from bisect import bisect_right
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from scripts.practice_metrics import (
    UTC,
    combined_activity,
    score_words,
    session_days,
    variant_pairs,
)

METRICS_VERSION = 1
CHANGES = ("wording", "difficulty", "follow_up", "scrap")
COUNTS = ("ref_words", "correct", "substitutions", "deletions", "insertions")
TIMES = ("elapsed_seconds", "active_seconds", "speaking_seconds")

SCHEMA = """
CREATE TABLE settings (timezone TEXT NOT NULL);
CREATE TABLE sessions (
    input_id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, revision INTEGER NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('short','longer','practice')), scenario_id TEXT NOT NULL,
    timezone TEXT NOT NULL, started_at TEXT NOT NULL, stopped_at TEXT NOT NULL,
    elapsed_seconds REAL NOT NULL, active_seconds REAL NOT NULL, speaking_seconds REAL NOT NULL,
    signature TEXT NOT NULL, imported_at TEXT NOT NULL, correction_reason TEXT,
    UNIQUE(session_id, revision)
);
CREATE VIEW current_sessions AS
    SELECT * FROM sessions s WHERE revision = (
        SELECT MAX(revision) FROM sessions WHERE session_id = s.session_id
    );
CREATE TABLE session_days (
    input_id INTEGER REFERENCES sessions, day TEXT, elapsed_seconds REAL,
    active_seconds REAL, speaking_seconds REAL, PRIMARY KEY(input_id, day)
);
CREATE TABLE intervals (
    input_id INTEGER REFERENCES sessions, kind TEXT, started_at TEXT, stopped_at TEXT,
    PRIMARY KEY(input_id, kind, started_at, stopped_at)
);
CREATE TABLE questions (
    input_id INTEGER REFERENCES sessions, question_id TEXT, day TEXT,
    disposition TEXT NOT NULL CHECK(disposition IN ('keep','revise','scrap')),
    final_revision TEXT NOT NULL, PRIMARY KEY(input_id, question_id)
);
CREATE TABLE question_revisions (
    input_id INTEGER, question_id TEXT, revision_id TEXT, kind TEXT, source_ref TEXT,
    reviewed INTEGER, reference_hash TEXT, variants_hash TEXT, rubric_version TEXT,
    PRIMARY KEY(input_id, question_id, revision_id),
    FOREIGN KEY(input_id, question_id) REFERENCES questions
);
CREATE TABLE attempts (
    input_id INTEGER, attempt_id TEXT, question_id TEXT, revision_id TEXT, day TEXT,
    attempted_at TEXT, status TEXT, confidence REAL, reliable INTEGER, scorable INTEGER,
    exclusion TEXT, ref_words INTEGER, correct INTEGER, substitutions INTEGER,
    deletions INTEGER, insertions INTEGER, accuracy REAL, wer REAL, rubric_result TEXT,
    PRIMARY KEY(input_id, attempt_id),
    FOREIGN KEY(input_id, question_id, revision_id) REFERENCES question_revisions,
    CHECK((scorable=0 AND ref_words IS NULL AND exclusion IS NOT NULL) OR
          (scorable=1 AND status='retained' AND ref_words>0
           AND correct=ref_words-substitutions-deletions AND exclusion IS NULL))
);
CREATE TABLE change_events (
    input_id INTEGER, event_id TEXT, question_id TEXT, day TEXT, requested_at TEXT,
    kind TEXT, old_revision TEXT, new_revision TEXT, disposition TEXT, reason TEXT,
    PRIMARY KEY(input_id, event_id),
    FOREIGN KEY(input_id, question_id, old_revision) REFERENCES question_revisions,
    FOREIGN KEY(input_id, question_id, new_revision) REFERENCES question_revisions
);
CREATE INDEX days_by_date ON session_days(day);
CREATE INDEX attempts_by_date ON attempts(day);
CREATE INDEX changes_by_date ON change_events(day);
CREATE INDEX questions_by_date ON questions(day);
CREATE TABLE daily_reports (
    day TEXT, report_revision INTEGER, input_cutoff INTEGER NOT NULL, metrics_version INTEGER NOT NULL,
    file_ref TEXT UNIQUE NOT NULL, generated_at TEXT NOT NULL, sha256 TEXT NOT NULL,
    metrics_json TEXT NOT NULL, PRIMARY KEY(day, report_revision)
);
PRAGMA user_version = 1;
"""


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def zone_for(name):
    if not isinstance(name, str) or len(name) > 100:
        raise ValueError("Specify an IANA time zone")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Unknown IANA time zone") from error


def _timestamp(value):
    if not isinstance(value, str):
        raise TypeError("Expected an ISO timestamp with UTC offset")
    try:
        stamp = datetime.fromisoformat(
            value[:-1] + "+00:00" if value.endswith("Z") else value
        )
    except ValueError as error:
        raise ValueError("Expected an ISO timestamp with UTC offset") from error
    if stamp.tzinfo is None:
        raise ValueError("Timestamps must include a UTC offset")
    return stamp.astimezone(UTC)


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return value


def _flag(value):
    if type(value) is not bool:
        raise ValueError("Review flags must be true or false")
    return value


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value
    ):
        raise ValueError("Use a short identifier without spaces or paths")
    return value


def _reason(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 240
    ):
        raise ValueError("Supply a short, printable reason (1 to 240 characters)")
    return value.strip()


def fields(row, required, optional=""):
    if (
        not isinstance(row, dict)
        or not set(required.split()) <= row.keys()
        or row.keys() - set((required + " " + optional).split())
    ):
        raise ValueError(
            f"Expected {required} with optional fields {optional or '(none)'}"
        )


def _unique(rows, key):
    if not isinstance(rows, list):
        raise TypeError("Expected a list of records")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Expected a record")
        identity = _identifier(row.get(key))
        if identity in result and encode(result[identity]) != encode(row):
            raise ValueError(f"Conflicting duplicate {key}")
        result[identity] = row
    return dict(sorted(result.items()))


def _revision(qid, revision):
    fields(
        revision,
        "revision_id kind source_ref",
        "reference reviewed variants rubric_version",
    )
    kind = revision["kind"]
    if kind not in ("scripted", "free-form"):
        raise ValueError("Expected a scripted or free-form revision")
    source = revision["source_ref"]
    if not isinstance(source, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,119}", source
    ):
        raise ValueError("Use a source identifier, not document contents")
    reference = revision.get("reference")
    variants = revision.get("variants")
    if reference is not None and not isinstance(reference, str):
        raise ValueError("Invalid reference")
    variant_pairs(variants)
    rubric = revision.get("rubric_version")
    if rubric is not None:
        _identifier(rubric)
        if kind != "free-form":
            raise ValueError("Only free-form answers use a rubric")
    if kind == "free-form" and (reference or variants):
        raise ValueError("Do not attach a script to a free-form revision")
    return {
        "question_id": qid,
        "revision_id": revision["revision_id"],
        "kind": kind,
        "source_ref": source,
        "reviewed": _flag(revision.get("reviewed", False)),
        "reference_hash": fingerprint(reference) if reference else None,
        "variants_hash": fingerprint(variants) if variants else None,
        "rubric_version": rubric,
    }


def _attempt(row, revision, discarded):
    reliable = _flag(row.get("reliable", False))
    confidence = row.get("confidence")
    if confidence is not None and not 0 <= _number(confidence) <= 1:
        raise ValueError("Confidence must be between zero and one")
    rubric = row.get("rubric_result")
    if rubric is not None and (
        not revision.get("rubric_version") or rubric not in ("met", "partial", "unmet")
    ):
        raise ValueError("A rubric result needs an agreed rubric version and rating")
    if (
        rubric is not None
        and revision.get("rubric_version") == "design-v1"
        and not revision.get("reviewed")
    ):
        raise ValueError("A design-v1 rating requires a reviewed revision")
    transcript = row.get("transcript")
    if transcript is not None and not isinstance(transcript, str):
        raise ValueError("Invalid transcript")
    reference = revision.get("reference")
    reviewed = revision.get("reviewed", False)
    metrics = score_words(
        reference if reviewed and not discarded else None,
        transcript,
        reliable=reliable,
        kind=revision["kind"],
        variants=revision.get("variants"),
    )
    if discarded:
        metrics["exclusion"] = "discarded"
    elif reference and not reviewed:
        metrics["exclusion"] = "unreviewed_reference"
    return dict(
        status="discarded" if discarded else "retained",
        confidence=confidence,
        reliable=reliable,
        rubric_result=None if discarded else rubric,
        **metrics,
    )


def _question(question, output, moment, day, transcripts):
    fields(question, "question_id disposition revisions attempts", "changes at")
    qid = question["question_id"]
    decision = question["disposition"]
    if decision not in ("keep", "revise", "scrap"):
        raise ValueError("Choose keep, revise or scrap for each question")
    versions = _unique(question["revisions"], "revision_id")
    if not versions:
        raise ValueError("Missing question revision")
    for version in versions.values():
        output["question_revisions"].append(_revision(qid, version))
    events = _unique(question.get("changes", []), "event_id")
    changes = sorted(events.values(), key=lambda e: _number(e.get("at")))
    current = (
        _identifier(changes[0].get("old_revision")) if changes else next(iter(versions))
    )
    chain = [current]
    seen = {current}
    times = []
    for event in changes:
        fields(event, "event_id at kind old_revision new_revision reason")
        old, new, kind = event["old_revision"], event["new_revision"], event["kind"]
        at = moment(event["at"])
        if (
            kind not in CHANGES
            or old != current
            or old not in versions
            or (times and at <= times[-1])
        ):
            raise ValueError("Change events need a chronological revision chain")
        if kind == "scrap":
            if new is not None or decision != "scrap":
                raise ValueError(
                    "A scrap request must end the question without a new revision"
                )
        elif _identifier(new) not in versions or new in seen:
            raise ValueError("Point each requested revision at a new reviewed version")
        else:
            seen.add(new)
        output["change_events"].append(
            {
                "question_id": qid,
                "event_id": event["event_id"],
                "day": day(at),
                "requested_at": at.isoformat(),
                "kind": kind,
                "old_revision": old,
                "new_revision": new,
                "disposition": "scrap" if new is None else "revise",
                "reason": _reason(event["reason"]),
            }
        )
        times.append(at)
        current = new
        chain.append(new)
    if (
        seen != versions.keys()
        or (decision == "revise" and not changes)
        or (decision == "keep" and changes)
    ):
        raise ValueError("Question disposition and linked revisions do not agree")
    attempts = _unique(question["attempts"], "attempt_id")
    boundaries = tuple(times)
    for row in attempts.values():
        fields(
            row,
            "attempt_id revision_id at",
            "reliable confidence transcript rubric_result",
        )
        at = moment(row["at"])
        revision = chain[bisect_right(boundaries, at)]
        if not revision or revision != row["revision_id"]:
            raise ValueError(
                "Attempt must use the question revision active at its timestamp"
            )
        times.append(at)
        transcripts[row["attempt_id"]] = row.get("transcript")
        output["attempts"].append(
            dict(
                question_id=qid,
                attempt_id=row["attempt_id"],
                revision_id=revision,
                day=day(at),
                attempted_at=at.isoformat(),
                **_attempt(row, versions[revision], decision == "scrap"),
            )
        )
    introduced = (
        moment(question["at"]) if "at" in question else min(times, default=moment(0))
    )
    if any(at < introduced for at in times):
        raise ValueError("A question cannot start after its attempts or changes")
    output["questions"].append(
        {
            "question_id": qid,
            "day": day(introduced),
            "disposition": decision,
            "final_revision": current or changes[-1]["old_revision"],
        }
    )


def prepare(record):
    """Validate one explicitly reviewed session and discard speech before persistence."""
    fields(
        record,
        "mode session_id scenario_id timezone started_at stopped_at timing_reviewed intervals questions",
        "correction",
    )
    if (
        record["mode"] not in ("short", "longer", "practice")
        or record["timing_reviewed"] is not True
    ):
        raise ValueError("Only explicitly reviewed practice sessions are eligible")
    zone = zone_for(record["timezone"])
    start, stop = _timestamp(record["started_at"]), _timestamp(record["stopped_at"])
    if not start < stop <= start + timedelta(days=7):
        raise ValueError("Expected a positive practice session of at most seven days")

    def moment(offset):
        at = start + timedelta(seconds=_number(offset))
        if not start <= at < stop:
            raise ValueError("Attempt and change offsets must fall within the session")
        return at

    def day(at):
        return at.astimezone(zone).date().isoformat()

    spans = set()
    if not isinstance(record["intervals"], list):
        raise TypeError("Supply reviewed practice intervals")
    for span in record["intervals"]:
        if not isinstance(span, list) or len(span) != 3 or not isinstance(span[0], str):
            raise ValueError("Intervals are [role, start seconds, end seconds]")
        spans.add((span[0], *(start + timedelta(seconds=_number(t)) for t in span[1:])))
    spans = sorted(spans)
    days = session_days(start, stop, spans, zone)
    data = {
        "session_days": [dict(day=d, **values) for d, values in days.items()],
        "intervals": [
            {"kind": kind, "started_at": a.isoformat(), "stopped_at": b.isoformat()}
            for kind, a, b in spans
        ],
        "questions": [],
        "question_revisions": [],
        "attempts": [],
        "change_events": [],
    }
    transcripts = {}
    for question in _unique(record["questions"], "question_id").values():
        _question(question, data, moment, day, transcripts)
    for table, key in (("attempts", "attempt_id"), ("change_events", "event_id")):
        if len({row[key] for row in data[table]}) != len(data[table]):
            raise ValueError(f"{key} must be unique within a session")
    session = dict(
        session_id=_identifier(record["session_id"]),
        mode=record["mode"],
        scenario_id=_identifier(record["scenario_id"]),
        timezone=zone.key,
        started_at=start.isoformat(),
        stopped_at=stop.isoformat(),
        **{key: sum(d[key] for d in days.values()) for key in TIMES},
    )
    correction = record.get("correction")
    if correction is not None:
        fields(correction, "replaces reason")
        if type(correction["replaces"]) is not int or correction["replaces"] < 1:
            raise ValueError("Specify the previous session revision")
        _reason(correction["reason"])
    # A corrected transcript can have identical edit counts. Keep only one
    # digest for the complete input, never the transcript or individual words.
    session["signature"] = fingerprint([session, data, transcripts])
    return session, data, correction


@contextmanager
def database(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError("Use a private practice directory (mode 0700)")
    path = root / "practice.sqlite3"
    with os.fdopen(
        os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "rb"
    ) as file:
        os.fchmod(file.fileno(), 0o600)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA.strip().split(";"):
                    if statement.strip():
                        db.execute(statement)
            elif version != 1:
                raise ValueError("Unsupported practice history version")
            yield db


def history_zone(db, name=None):
    row = db.execute("SELECT timezone FROM settings").fetchone()
    if row:
        if name is not None and name != row[0]:
            raise ValueError("Use the same IANA time zone for this history")
        return zone_for(row[0])
    zone = zone_for(name)
    db.execute("INSERT INTO settings VALUES (?)", (zone.key,))
    return zone


def _insert(db, table, row):
    # Column names come only from the allow-listed records constructed above.
    sql = f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})"
    return db.execute(sql, tuple(row.values())).lastrowid


def store_session(db, prepared):
    session, data, correction = prepared
    history_zone(db, session["timezone"])
    previous = db.execute(
        "SELECT * FROM current_sessions WHERE session_id=?", (session["session_id"],)
    ).fetchone()
    if previous and previous["signature"] == session["signature"]:
        return previous["revision"]
    if previous:
        if (
            not correction
            or correction["replaces"] != previous["revision"]
            or session["mode"] != previous["mode"]
        ):
            raise ValueError(
                "Changed session requires a correction naming its latest revision and reason"
            )
    elif correction:
        raise ValueError("Cannot correct a missing session")
    revision = previous["revision"] + 1 if previous else 1
    input_id = _insert(
        db,
        "sessions",
        dict(
            **session,
            revision=revision,
            imported_at=now(),
            correction_reason=correction["reason"] if correction else None,
        ),
    )
    for table, rows in data.items():
        for row in rows:
            _insert(db, table, dict(input_id=input_id, **row))
    return revision


def _totals(rows):
    totals = {key: sum(row[key] or 0 for row in rows) for key in COUNTS}
    n = totals["ref_words"]
    errors = n - totals["correct"] + totals["insertions"]
    totals.update(
        accuracy=totals["correct"] / n if n else None, wer=errors / n if n else None
    )
    return totals


def _durations(db, label, zone, sessions):
    # Local dates are normally disjoint takes. Only overlapping sessions
    # need the reviewed spans to avoid double counting the same second.
    totals = {k: round(sum(r[k] for r in sessions), 6) for k in TIMES}
    if all(
        sessions[i - 1]["stopped_at"] <= sessions[i]["started_at"]
        for i in range(1, len(sessions))
    ):
        return totals

    def spans(session):
        rows = db.execute(
            "SELECT kind,started_at,stopped_at FROM intervals WHERE input_id=?",
            (session["input_id"],),
        )
        return (
            _timestamp(session["started_at"]),
            _timestamp(session["stopped_at"]),
            [(kind, _timestamp(a), _timestamp(b)) for kind, a, b in rows],
        )

    active, speaking = combined_activity(
        date.fromisoformat(label), zone, map(spans, sessions)
    )
    totals.update(active_seconds=round(active, 6), speaking_seconds=round(speaking, 6))
    return totals


def _mark_requests(db, questions, day):
    """Distinguish a form's proposed edit from a completed reviewed revision."""
    # The request and the attempt can straddle midnight. Check the source pair
    # too, since a reviewed import can legitimately name a revision "requested".
    for input_id, qid, previous in db.execute(
        """SELECT c.input_id, c.question_id, c.old_revision
           FROM session_days d JOIN change_events c USING(input_id)
           JOIN question_revisions old ON old.input_id=c.input_id
             AND old.question_id=c.question_id AND old.revision_id=c.old_revision
           JOIN question_revisions new ON new.input_id=c.input_id
             AND new.question_id=c.question_id AND new.revision_id=c.new_revision
           WHERE d.day=? AND c.new_revision='requested'
             AND new.source_ref=old.source_ref || '/request'
             AND new.reviewed=0 AND new.reference_hash IS NULL
             AND new.rubric_version IS NULL""",
        (day,),
    ):
        row = questions.get((input_id, qid))
        if (
            row
            and row["disposition"] == "revise"
            and row["final_revision"] == "requested"
        ):
            row["request_from"] = previous


def snapshot(db, day):
    """Recompute from latest session revisions, including six prior local dates."""
    if type(day) is not date:
        raise TypeError("Select a calendar day")
    zone = history_zone(db)
    dates = [(day - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
    days = {
        d: {"sessions": [], "questions": {}, "attempts": [], "changes": []}
        for d in dates
    }

    def records(table, columns, order):
        return db.execute(
            f"""
            SELECT r.*, s.session_id, s.revision {columns}
            FROM {table} r JOIN current_sessions s USING(input_id)
            WHERE r.day BETWEEN ? AND ? ORDER BY {order}
        """,
            (dates[0], dates[-1]),
        )

    for row in records(
        "session_days",
        ", s.scenario_id, s.started_at, s.stopped_at",
        "s.started_at, s.session_id",
    ):
        days[row["day"]]["sessions"].append(dict(row))
    for row in records("questions", "", "s.session_id, r.question_id"):
        days[row["day"]]["questions"][row["input_id"], row["question_id"]] = dict(row)

    # A question crossing midnight is counted once on each day it was used.
    for table, target, order in (
        ("attempts", "attempts", "attempted_at, attempt_id"),
        ("change_events", "changes", "requested_at, event_id"),
    ):
        rubric = ", v.rubric_version" if table == "attempts" else ""
        join = (
            """JOIN question_revisions v ON v.input_id=r.input_id
               AND v.question_id=r.question_id AND v.revision_id=r.revision_id"""
            if table == "attempts"
            else ""
        )
        for row in db.execute(
            f"""
            SELECT r.*, s.session_id, q.disposition AS decision, q.final_revision {rubric}
            FROM {table} r JOIN current_sessions s USING(input_id)
            JOIN questions q USING(input_id, question_id)
            {join}
            WHERE r.day BETWEEN ? AND ? ORDER BY r.{order}, s.session_id
        """,
            (dates[0], dates[-1]),
        ):
            target_day = days[row["day"]]
            item = dict(row)
            if not item.get("rubric_result"):
                item.pop("rubric_version", None)
            target_day[target].append(item)
            key = row["input_id"], row["question_id"]
            if key not in target_day["questions"]:
                target_day["questions"][key] = {
                    "input_id": row["input_id"],
                    "session_id": row["session_id"],
                    "question_id": row["question_id"],
                    "disposition": row["decision"],
                    "final_revision": row["final_revision"],
                }

    daily = []
    for label, evidence in days.items():
        sessions, attempts = evidence["sessions"], evidence["attempts"]
        questions = evidence["questions"].values()
        discarded = sum(row["disposition"] == "scrap" for row in questions)
        exclusions = {}
        for row in attempts:
            if not row["scorable"]:
                reason = row["exclusion"]
                exclusions[reason] = exclusions.get(reason, 0) + 1
        n_discarded = exclusions.get("discarded", 0)
        daily.append(
            dict(
                day=label,
                sessions=len(sessions),
                **_durations(db, label, zone, sessions),
                retained_questions=len(questions) - discarded,
                discarded_questions=discarded,
                retained_attempts=len(attempts) - n_discarded,
                discarded_attempts=n_discarded,
                scored=len(attempts) - sum(exclusions.values()),
                excluded=sum(exclusions.values()),
                exclusions=exclusions,
                changes={
                    kind: sum(r["kind"] == kind for r in evidence["changes"])
                    for kind in CHANGES
                },
                **_totals(attempts),
            )
        )
    weekly = _totals(daily)
    for key in (
        *TIMES,
        "scored",
        "excluded",
        "retained_attempts",
        "discarded_attempts",
    ):
        weekly[key] = sum(row[key] for row in daily)
    weekly["sessions"] = len(
        {s["input_id"] for d in days.values() for s in d["sessions"]}
    )
    today = days[dates[-1]]
    _mark_requests(db, today["questions"], dates[-1])
    today["questions"] = list(today["questions"].values())
    return {
        "timezone": zone.key,
        "day": dates[-1],
        "metrics_version": METRICS_VERSION,
        "days": daily,
        "week": weekly,
        "evidence": today,
        "inputs": sorted({s["input_id"] for d in days.values() for s in d["sessions"]}),
    }
