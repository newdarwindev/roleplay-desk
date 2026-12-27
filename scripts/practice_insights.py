"""Read-only local progress and access to the exact PDFs saved on a given day."""

import base64
import hashlib
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache

from scripts import practice_history as history
from scripts.practice_form import QUESTION, SESSION, question_rubric
from src.practice_library import number, require

RATINGS = ("met", "partial", "unmet")
METRICS = ("sessions", "active_seconds", "speaking_seconds", "retained_attempts")
PDF_ERROR = "Saved report is unavailable or failed verification."


def _day(value):
    require(
        isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value),
        "Choose a report date.",
    )
    return date.fromisoformat(value)


@contextmanager
def _history(library):
    """Do not create an empty history, migrate it or open the recorder's store."""
    reports = library.path.parent / "Reports"
    path = reports / "practice.sqlite3"
    require(
        not reports.parent.is_symlink()
        and not reports.is_symlink()
        and not path.is_symlink(),
        "Use the original local practice history.",
    )
    if not path.exists():
        yield None, reports
        return
    require(
        path.is_file() and not reports.stat().st_mode & 0o077,
        "Use the original local practice history.",
    )
    with closing(
        sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(
            db.execute("PRAGMA user_version").fetchone()[0] == 1,
            "Unsupported practice history version.",
        )
        yield db, reports


def _verified_pdf(directory, row):
    """Use the canonical file name, never a path supplied by a page or database."""
    require(row is not None, PDF_ERROR)
    filename = f"practice-{_day(row['day'])}-r{row['report_revision']:03}.pdf"
    require(row["file_ref"] == filename, PDF_ERROR)
    try:
        folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(
                filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder
            )
        finally:
            os.close(folder)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(
                stat.S_ISREG(info.st_mode) and info.st_size <= 32 * 1024 * 1024,
                PDF_ERROR,
            )
            content = stream.read(info.st_size + 1)
    except OSError as exc:
        raise ValueError(PDF_ERROR) from exc
    require(
        content.startswith(b"%PDF-")
        and content.rstrip().endswith(b"%%EOF")
        and hashlib.sha256(content).hexdigest() == row["sha256"],
        PDF_ERROR,
    )
    return content


def _revisions(db, reports, selected):
    # Read only the selected day. Weeks or years of other PDF files stay closed.
    revisions = []
    for row in db.execute(
        """SELECT day, report_revision, generated_at, file_ref, sha256 FROM daily_reports
           WHERE day=? ORDER BY report_revision""",
        (selected.isoformat(),),
    ):
        try:
            _verified_pdf(reports, row)
            verified = True
        except ValueError:
            verified = False
        revisions.append(
            {
                "revision": row["report_revision"],
                "original": row["report_revision"] == 1,
                "generated_at": row["generated_at"],
                "verified": verified,
            }
        )
    return revisions


def open_pdf(library, data):
    history.fields(data, "day revision")
    selected, revision = _day(data["day"]), number(data, "revision")
    with _history(library) as (db, reports):
        require(db is not None, PDF_ERROR)
        row = db.execute(
            """SELECT day, report_revision, file_ref, sha256 FROM daily_reports
               WHERE day=? AND report_revision=?""",
            (selected.isoformat(), revision),
        ).fetchone()
        content = _verified_pdf(reports, row)
        return {
            "pdf": row["file_ref"],
            "content": base64.b64encode(content).decode("ascii"),
        }


def _verified_topic(edition, row):
    """Link by stable source and the exact rubric, never by similar topic names."""
    scenario, revision, qid = row["scenario_id"], row["revision_id"], row["question_id"]
    match = QUESTION.fullmatch(qid)
    if not (
        match
        and re.fullmatch(r"r[1-9][0-9]{0,17}", revision)
        and row["source_ref"] == f"library/{scenario}/{revision}/{qid}"
    ):
        return None
    version = int(revision[1:])
    entry = edition(scenario, version)
    index = int(match[1]) - 1
    if not entry or index >= len(entry["questions"]):
        return None
    question = entry["questions"][index]
    if match[2] and int(match[2]) > len(question["followUps"]):
        return None
    if row["rubric_version"] == "design-v1":
        if not row["reviewed"]:
            return None
    elif not SESSION.fullmatch(row["session_id"]) or row[
        "rubric_version"
    ] != question_rubric(entry, index, qid):
        return None
    return scenario, version, index, question["topic"]


def _ratings(db, library, trend):
    """Explicit rubric results stay separate from self-checks and word metrics."""
    rows = db.execute(
        """SELECT a.question_id, a.revision_id, a.day, a.rubric_result,
                  v.rubric_version, v.source_ref, v.reviewed, s.scenario_id, s.session_id
           FROM attempts a JOIN current_sessions s USING(input_id)
           JOIN question_revisions v USING(input_id, question_id, revision_id)
           WHERE a.day BETWEEN ? AND ? AND a.status='retained' AND v.kind='free-form'
             AND a.rubric_result IN ('met','partial','unmet')
             AND v.rubric_version IS NOT NULL""",
        (trend[0]["day"], trend[-1]["day"]),
    )
    totals, unmapped = {}, 0
    by_day = {point["day"]: point["rubric"] for point in trend if point["available"]}
    with library.connection() as catalog:
        catalog.execute("PRAGMA query_only=ON")
        catalog.execute("BEGIN")

        @lru_cache(maxsize=32)
        def edition(scenario, revision):
            try:
                entry = library.lookup(catalog, {"id": scenario, "revision": revision})
            except ValueError:
                return None
            if entry["id"] == scenario and entry["revision"] == revision:
                return entry

        for row in rows:
            if row["day"] not in by_day:
                continue
            key = _verified_topic(edition, row)
            if key is None:
                if not row["reviewed"]:
                    continue
                unmapped += 1
            else:
                counts = totals.setdefault(key, dict.fromkeys(RATINGS, 0))
                counts[row["rubric_result"]] += 1
            by_day[row["day"]][row["rubric_result"]] += 1
    topics = [
        {
            "scenario": scenario,
            "revision": revision,
            "question_id": f"q{index + 1}",
            "topic": topic,
            **counts,
            "rated": sum(counts.values()),
        }
        for (scenario, revision, index, topic), counts in sorted(totals.items())
        if counts["partial"] or counts["unmet"]
    ]
    return topics, unmapped


def insights(library, data):
    """Show the latest reviewed inputs alongside immutable exported editions."""
    history.fields(data, "", "day")
    with _history(library) as (db, reports):
        days, zone = [], None
        if db is not None:
            settings = db.execute("SELECT timezone FROM settings").fetchone()
            if settings:
                zone = history.zone_for(settings[0])
                days = [
                    row[0]
                    for row in db.execute(
                        """SELECT day FROM session_days JOIN current_sessions USING(input_id)
                       UNION SELECT day FROM daily_reports ORDER BY day DESC"""
                    )
                ]
        fallback = days[0] if days else datetime.now(zone).date().isoformat()
        selected = _day(data.get("day", fallback))
        require(
            selected >= date.min + timedelta(days=6),
            "Choose a date on or after 0001-01-07.",
        )
        labels = [(selected - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
        points = history.snapshot(db, selected)["days"] if zone else []
        trend = []
        for i, label in enumerate(labels):
            point = points[i] if points else None
            present = bool(point and point["sessions"])
            trend.append(
                {
                    "day": label,
                    "available": present,
                    **{k: point[k] if present else None for k in METRICS},
                    "rubric": dict.fromkeys(RATINGS, 0 if present else None),
                }
            )
        topics, unmapped = _ratings(db, library, trend) if points else ([], 0)
        return {
            "day": selected.isoformat(),
            "timezone": zone.key if zone else "UTC",
            "days": days,
            "trend": trend,
            "weak_topics": topics,
            "unmapped_ratings": unmapped,
            "revisions": _revisions(db, reports, selected) if zone else [],
        }
