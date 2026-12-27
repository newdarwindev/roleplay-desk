"""Offline practice review, import and revisioned daily PDF export."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from scripts import practice_history as history

HOME = Path.home() / "Movies/Roleplay Desk"
DEFAULT_DIRECTORY = (
    Path.home() / "Library/Application Support/Roleplay Desk/Practice/Reports"
)
MAX_INPUT = 8 * 1024 * 1024


def ingest(root, home, raw):
    """All sessions in a review batch succeed or fail together."""
    from scripts import practice_review

    if len(raw) > MAX_INPUT:
        raise ValueError("Review exceeds 8 MiB. Import smaller batches")
    value = json.loads(raw, object_pairs_hook=practice_review.unique_fields)
    records = value if isinstance(value, list) else [value]
    if not records:
        raise ValueError("No practice sessions supplied")
    prepared = []
    for record in records:
        if not isinstance(record, dict) or record.get("timing_reviewed") is not True:
            raise ValueError(
                "Review the practice intervals and set timing_reviewed to true"
            )
        if record.get("mode") in ("short", "longer"):
            record = practice_review.hydrate(home, record)
        elif record.get("mode") != "practice" or practice_review.SID.fullmatch(
            str(record.get("session_id"))
        ):
            raise ValueError(
                "Import only practice records or reviewed short and longer drafts"
            )
        prepared.append(history.prepare(record))
    with history.database(root) as db:
        return {
            row[0]["session_id"]: history.store_session(db, row) for row in prepared
        }


def _write_pdf(root, data, metadata):
    from scripts.practice_pdf import render

    destination = root / metadata["file_ref"]
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        render(path, data, metadata)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        # Publish a finished file without replacing a previous or unrelated PDF.
        os.link(path, destination)
        return digest
    finally:
        path.unlink(missing_ok=True)


def _link_reviews(db, root, data):
    """Enrich a new export without editing a past PDF or inferring approval from text."""
    changes = data["evidence"]["changes"]
    path = root.parent / "scenarios.sqlite3"
    if (
        root.name != "Reports"
        or not any(c["session_id"].startswith("library-") for c in changes)
        or not path.is_file()
    ):
        return
    if path.is_symlink():
        raise ValueError("Use the original local practice library.")
    db.execute("ATTACH DATABASE ? AS catalog", (str(path),))
    if not db.execute(
        "SELECT 1 FROM catalog.sqlite_master WHERE type='table' AND name='report_requests'"
    ).fetchone():
        return
    linked = db.execute(
        """SELECT c.input_id, c.event_id, r.suggestion, r.owner, r.decided_at,
                  r.edited_part, s.status, s.result, s.result_revision
           FROM main.change_events c JOIN main.current_sessions h USING(input_id)
           JOIN catalog.report_requests r ON r.session_id=h.session_id
             AND r.signature=h.signature AND r.event_id=c.event_id
           JOIN catalog.suggestions s ON s.id=r.owner AND s.scenario=h.scenario_id
           WHERE c.day=? AND h.mode='practice'""",
        (data["day"],),
    )
    by_event = {(row["input_id"], row["event_id"]): dict(row) for row in linked}
    for change in changes:
        review = by_event.get((change["input_id"], change["event_id"]))
        if review:
            change["review"] = review


def _retain_reviews(changes, latest):
    """Keep saved decisions when exporting without the local review application."""
    if not changes or latest is None:
        return
    # The last report can carry review outcomes that are not session inputs.
    # Never copy its measurements or consult another application's files.
    saved = json.loads(latest["metrics_json"])
    previous = saved.get("evidence", {}).get("changes", [])
    by_event = {
        (row["input_id"], row["event_id"]): row for row in previous if "review" in row
    }
    for change in changes:
        if "review" in change:
            continue
        prior = by_event.get((change["input_id"], change["event_id"]))
        # Input IDs are immutable across re-exports and change on correction.
        # Also require every original event field to agree.
        if prior and prior == (change | {"review": prior["review"]}):
            change["review"] = prior["review"]


def daily(root, day=None, timezone=None, *, reviewed=None, source_event=None):
    """Optionally save a reviewed session and publish its PDF in one transaction."""
    root = Path(root)
    published = None
    try:
        with history.database(root) as db:
            if source_event is not None:
                event = db.execute(
                    """SELECT day FROM current_sessions JOIN change_events USING(input_id)
                       WHERE session_id=? AND signature=? AND event_id=?""",
                    source_event,
                ).fetchone()
                if not event:
                    raise ValueError(
                        "This request no longer matches the current session."
                    )
                day = date.fromisoformat(event["day"])
            if reviewed is not None:
                history.store_session(db, reviewed)
            zone = history.history_zone(db, timezone)
            day = day or datetime.now(zone).date()
            data = history.snapshot(db, day)
            _link_reviews(db, root, data)
            latest = db.execute(
                "SELECT * FROM daily_reports WHERE day=? ORDER BY report_revision DESC LIMIT 1",
                (day.isoformat(),),
            ).fetchone()
            _retain_reviews(data["evidence"]["changes"], latest)
            metrics = history.encode(data)
            if latest and latest["metrics_json"] == metrics:
                existing = root / latest["file_ref"]
                if (
                    existing.is_file()
                    and not existing.is_symlink()
                    and hashlib.sha256(existing.read_bytes()).hexdigest()
                    == latest["sha256"]
                ):
                    return existing, data
            revision = latest["report_revision"] + 1 if latest else 1
            file_ref = f"practice-{day.isoformat()}-r{revision:03}.pdf"
            metadata = {
                "day": day.isoformat(),
                "report_revision": revision,
                "input_cutoff": db.execute(
                    "SELECT COALESCE(MAX(input_id), 0) FROM sessions"
                ).fetchone()[0],
                "metrics_version": history.METRICS_VERSION,
                "file_ref": file_ref,
                "generated_at": history.now(),
            }
            digest = _write_pdf(root, data, metadata)
            published = root / file_ref
            db.execute(
                """INSERT INTO daily_reports
                (day, report_revision, input_cutoff, metrics_version, file_ref, generated_at, sha256, metrics_json)
                VALUES (:day, :report_revision, :input_cutoff, :metrics_version, :file_ref, :generated_at, :sha256, :metrics_json)""",
                dict(**metadata, sha256=digest, metrics_json=metrics),
            )
        return published, data
    except BaseException:
        if published is not None:
            published.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(prog="desk report", description=__doc__)
    parser.add_argument(
        "--directory",
        type=Path,
        default=DEFAULT_DIRECTORY,
        help="Private directory for practice.sqlite3 and PDFs",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    session = actions.add_parser(
        "session", help="Manually time practice with the local question bank"
    )
    session.add_argument(
        "--open", action="store_true", help="Open the private practice tab"
    )
    draft = actions.add_parser(
        "draft", help="Suggest intervals for one completed practice take"
    )
    draft.add_argument("session")
    draft.add_argument(
        "--timezone", required=True, help="IANA time zone used during capture"
    )
    actions.add_parser(
        "import", help="Read a reviewed practice session or array from standard input"
    )
    export = actions.add_parser(
        "daily", help="Write the daily PDF for a local date (default today)"
    )
    export.add_argument("day", nargs="?", type=date.fromisoformat, metavar="YYYY-MM-DD")
    export.add_argument(
        "--timezone", help="IANA time zone, required only for an empty history"
    )
    export.add_argument(
        "--json", action="store_true", help="Also print daily and weekly totals"
    )
    args = parser.parse_args(argv)
    if args.action == "session":
        from scripts import practice_session

        practice_session.run(args.directory, args.open)
    elif args.action == "draft":
        from scripts import practice_review

        record = practice_review.draft(
            HOME, args.session, history.zone_for(args.timezone)
        )
        print(json.dumps(record, indent=2))
    elif args.action == "import":
        revisions = ingest(args.directory, HOME, sys.stdin.buffer.read(MAX_INPUT + 1))
        print(history.encode(revisions))
    else:
        path, data = daily(args.directory, args.day, args.timezone)
        if args.json:
            print(
                history.encode(
                    {"pdf": str(path), "days": data["days"], "week": data["week"]}
                )
            )
        else:
            print(path)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
    ) as error:
        raise SystemExit(f"Practice report: {error}") from None
