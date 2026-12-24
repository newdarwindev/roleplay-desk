"""Private text-only interview archive in the Strix desktop user's data directory."""

import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from .profile_schema import profile
else:
    from profile_schema import profile


@contextmanager
def database(readonly=False):
    file = Path("history.sqlite3").resolve()
    if readonly and not file.is_file():
        yield None
        return
    if not readonly:
        with os.fdopen(os.open(file, os.O_CREAT | os.O_WRONLY, 0o600), "wb"):
            pass
        file.chmod(0o600)
    mode = "ro" if readonly else "rw"
    with (
        closing(
            sqlite3.connect(file.as_uri() + "?mode=" + mode, uri=True, timeout=3)
        ) as db,
        db,
    ):
        if not readonly:
            db.execute("""CREATE TABLE IF NOT EXISTS interviews(
                session TEXT PRIMARY KEY, started REAL NOT NULL, ended REAL,
                context_json TEXT NOT NULL CHECK(json_valid(context_json)),
                interview_json TEXT NOT NULL CHECK(json_valid(interview_json))
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS latest ON interviews(started DESC)")
        yield db


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def start(sid, data, at):
    clean = profile(data)
    with database() as db:
        db.execute(
            "INSERT INTO interviews(session,started,context_json,interview_json) VALUES (?,?,?,?)",
            (sid, at, dump(clean), dump({"session": sid, "turns": []})),
        )
    return clean


def answer(root, question, text, origin):
    with (root / "answers.jsonl").open("a") as out:
        print(
            dump(
                {
                    "at": time.time(),
                    "role": "ANSWER",
                    "question_at": question,
                    "text": text,
                    "origin": origin,
                }
            ),
            file=out,
        )


def collect(sid, root, ended):
    entries = []
    for filename in ["events.jsonl", "answers.jsonl"]:
        path = root / filename
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("role") in (
                "STATUS",
                "INTERVIEWER",
                "YOU",
                "SAMPLE",
                "ANSWER",
                "PROBLEM",
            ):
                entries.append(
                    {
                        k: event[k]
                        for k in (
                            "at",
                            "role",
                            "text",
                            "question_at",
                            "origin",
                            "ms",
                            "number",
                            "anchor",
                        )
                        if k in event
                    }
                )
    entries.sort(key=lambda event: event["at"])
    return {"session": sid, "ended": ended, "turns": entries}


def save(sid, root, *, final=False):
    ended = time.time() if final else None
    interview = collect(sid, root, ended)
    with database() as db:
        db.execute(
            "UPDATE interviews SET ended=?, interview_json=? WHERE session=? AND ended IS NULL",
            (ended, dump(interview), sid),
        )


def recover():
    with database() as db:
        unfinished = list(
            db.execute("SELECT session FROM interviews WHERE ended IS NULL")
        )
    for (sid,) in unfinished:
        if sid.isascii() and sid.replace("-", "").isalnum():
            save(sid, Path("sessions") / sid, final=True)


def get(sid, *, summary=False):
    with database(readonly=True) as db:
        if db is None:
            return None
        row = db.execute(
            "SELECT context_json,started,ended,CASE WHEN ? THEN NULL ELSE interview_json END FROM interviews WHERE session=?",
            (summary, sid),
        ).fetchone()
    if not row:
        return None
    data = {
        "session": sid,
        "profile": json.loads(row[0]),
        "started": row[1],
        "ended": row[2],
    }
    if row[3]:
        data["turns"] = json.loads(row[3])["turns"]
    return data


def page(offset, limit=6):
    if type(offset) is not int or offset < 0 or offset > 1000000:
        raise ValueError("Invalid page")
    with database(readonly=True) as db:
        if db is None:
            return {"items": [], "more": False}
        rows = db.execute(
            """SELECT session,started,ended, json_extract(context_json,'$.mode'),
            json_extract(context_json,'$.candidate.name'),json_extract(context_json,'$.vacancy.title')
            FROM interviews WHERE ended IS NOT NULL ORDER BY started DESC LIMIT ? OFFSET ?""",
            (limit + 1, offset),
        ).fetchall()
    return {
        "items": [
            dict(zip(("session", "started", "ended", "mode", "name", "title"), row))
            for row in rows[:limit]
        ],
        "more": len(rows) > limit,
    }
