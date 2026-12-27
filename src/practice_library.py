"""Versioned, local-only system design exercises. No recorder or interview state."""

import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

GENERIC = "ai-system-design"
LANES = (
    "Retrieval and ingestion",
    "Agents and orchestration",
    "Evaluation and inference",
    "Platforms and delivery",
)
CHANGE_LABELS = {
    "wording": "Rewrite wording",
    "difficulty": "Change difficulty",
    "follow_up": "Change follow-up",
    "scrap": "Replace discarded question",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def field(data, key, limit, optional=False):
    value = data.get(key, "")
    require(isinstance(value, str), f"Expected text for {key}.")
    value = value.strip()
    require(optional or value, f"Enter {key}.")
    require(len(value) <= limit, f"Keep {key} within {limit} characters.")
    require(
        not any(ord(c) < 32 and c not in "\n\r\t" for c in value), "Use plain text."
    )
    return value


def number(data, key, minimum=1):
    n = data.get(key)
    require(type(n) is int and minimum <= n < 2**63, f"Invalid {key}.")
    return n


def exercise(data):
    """Normalize one user-created practice question."""
    require(isinstance(data, dict), "Provide a practice question.")
    follow = data.get("followUps")
    require(
        isinstance(follow, list)
        and len(follow) == 2
        and all(isinstance(f, dict) for f in follow),
        "Provide two follow-ups and their answers.",
    )
    parts = [
        {"prompt": field(f, "prompt", 600), "answer": field(f, "answer", 1600)}
        for f in follow
    ]
    prompt = field(data, "prompt", 800)
    require(
        len({p.casefold() for p in [prompt, *(f["prompt"] for f in parts)]}) == 3,
        "Use distinct questions for both follow-ups.",
    )
    rubric = data.get("rubric")
    require(
        isinstance(rubric, list) and 2 <= len(rubric) <= 6,
        "List 2 to 6 rubric criteria.",
    )
    criteria = [field({"criterion": c}, "criterion", 320) for c in rubric]
    require(len(set(criteria)) == len(criteria), "Use distinct rubric criteria.")
    return {
        "topic": field(data, "topic", 100),
        "prompt": prompt,
        "answer": field(data, "answer", 2400),
        "followUps": parts,
        "rubric": criteria,
    }


def starter_sets():
    root = Path(__file__).resolve().parents[1]
    entry = json.loads(
        (root / "mock/practice" / f"{GENERIC}.json").read_text(encoding="utf-8")
    )
    require(
        entry["id"] == GENERIC and number(entry, "revision") == 1,
        "Unexpected starter identity.",
    )
    field(entry, "title", 100)
    field(entry, "summary", 350)
    require(entry.get("questions"), "Empty question set.")
    for q in entry["questions"]:
        normalized = exercise(q)
        normalized["sketch"] = [
            field({"step": step}, "step", 80) for step in q["sketch"]
        ]
        require(normalized["sketch"], "Provide an example flow for each lane.")
        require(q == normalized, "Invalid content in the starter set.")
    require(
        tuple(q["topic"] for q in entry["questions"]) == LANES,
        "The generic interview needs all four lanes in sequence.",
    )
    return (entry,)


class Library:
    """All decisions and their immutable revisions commit in one transaction."""

    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.path = directory / "scenarios.sqlite3"
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS revisions (
                    id TEXT NOT NULL, revision INTEGER NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY (id, revision)
                );
                CREATE TABLE IF NOT EXISTS suggestions (
                    id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
                    scenario TEXT NOT NULL, revision INTEGER NOT NULL, question TEXT NOT NULL,
                    request TEXT NOT NULL, topic TEXT NOT NULL, rationale TEXT NOT NULL,
                    status TEXT DEFAULT 'pending', merged_into INTEGER REFERENCES suggestions(id),
                    result TEXT, result_revision INTEGER,
                    FOREIGN KEY (scenario, revision) REFERENCES revisions(id, revision),
                    FOREIGN KEY (result, result_revision) REFERENCES revisions(id, revision)
                );
                CREATE TABLE IF NOT EXISTS report_requests (
                    suggestion INTEGER PRIMARY KEY REFERENCES suggestions(id),
                    session_id TEXT NOT NULL, event_id TEXT NOT NULL, signature TEXT NOT NULL,
                    question_index INTEGER NOT NULL, part INTEGER NOT NULL,
                    kind TEXT NOT NULL, requested_at TEXT NOT NULL,
                    owner INTEGER NOT NULL REFERENCES suggestions(id),
                    decided_at TEXT, edited_part INTEGER,
                    UNIQUE(session_id, event_id)
                );
            """)
            for entry in starter_sets():
                db.execute(
                    "INSERT OR IGNORE INTO revisions VALUES (?, ?, ?)",
                    (entry["id"], entry["revision"], json.dumps(entry)),
                )
                require(
                    self.lookup(db, entry) == entry,
                    "Bundled changes require a new revision.",
                )

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    @staticmethod
    def lookup(db, ref):
        key = field(ref, "id", 100), number(ref, "revision")
        row = db.execute(
            "SELECT body FROM revisions WHERE id=? AND revision=?", key
        ).fetchone()
        require(row, "Unknown scenario revision.")
        return json.loads(row["body"])

    def catalog(self):
        with self.connection() as db:
            rows = db.execute(
                "SELECT id, MAX(revision) AS revision FROM revisions GROUP BY id ORDER BY MIN(rowid)"
            )
            entries = []
            for ref in rows:
                entry = self.lookup(db, dict(ref))
                entry["count"] = len(entry.pop("questions"))
                entries.append(entry)
            pending = db.execute(
                "SELECT count(*) FROM suggestions WHERE status IN ('pending','deferred')"
            ).fetchone()[0]
            return {"entries": entries, "pending": pending}

    def compose(self, data):
        """Save a reviewed, hypothetical multi-round practice scenario."""
        require(isinstance(data, dict), "Provide a practice scenario.")
        try:
            encoded = json.dumps(
                data, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise ValueError("Use valid text in the practice scenario.") from exc
        require(len(encoded) <= 65536, "Keep the scenario within 65536 UTF-8 bytes.")
        title = field(data, "title", 100)
        summary = field(data, "summary", 350)
        minutes = data.get("minutes")
        require(
            minutes in (30, 45, 60) and type(minutes) is int,
            "Choose 30, 45, or 60 minutes.",
        )
        raw_questions = data.get("questions")
        require(
            isinstance(raw_questions, list) and raw_questions,
            "Add at least one practice round.",
        )
        questions = [exercise(question) for question in raw_questions]
        with self.connection(write=True) as db:
            self.check_title(db, title)
            entry = {
                "id": f"custom-compose-{secrets.token_hex(8)}",
                "revision": 1,
                "title": title,
                "summary": summary,
                "minutes": minutes,
                "questions": questions,
            }
            self.insert_revision(db, entry)
            entry["count"] = len(entry.pop("questions"))
            return entry

    @staticmethod
    def check_title(db, title):
        titles = db.execute("SELECT body FROM revisions WHERE revision=1")
        require(
            all(
                json.loads(row[0])["title"].casefold() != title.casefold()
                for row in titles
            ),
            "Choose a new title or add a revision to that scenario.",
        )

    @staticmethod
    def insert_revision(db, entry):
        db.execute(
            "INSERT INTO revisions VALUES (?, ?, ?)",
            (entry["id"], entry["revision"], json.dumps(entry)),
        )

    def scenario(self, ref):
        with self.connection() as db:
            entry = self.lookup(db, ref)
            # Older editions may predate the edited marker. Never pair their
            # changed text with bundled hints or rewrite a historical row.
            if entry["revision"] > 1:
                original = self.lookup(db, {"id": entry["id"], "revision": 1})
                for old, current in zip(original["questions"], entry["questions"]):
                    if current != old:
                        current["edited"] = True
                        current.pop("sketch", None)
            return entry

    def suggest(self, data):
        with self.connection(write=True) as db:
            entry = self.lookup(db, data)
            index, part = number(data, "index", 0), number(data, "part", 0)
            require(index < len(entry["questions"]) and part <= 2, "Unknown question.")
            question = entry["questions"][index]
            turn = question if part == 0 else question["followUps"][part - 1]
            cursor = db.execute(
                """INSERT INTO suggestions (scenario, revision, question, request, topic, rationale)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    entry["id"],
                    entry["revision"],
                    turn["prompt"],
                    field(data, "request", 800),
                    field(data, "topic", 100, optional=True),
                    field(data, "rationale", 1200, optional=True),
                ),
            )
            return {"id": cursor.lastrowid}

    def queue_change(self, event, revision, index, part, *, already_exported=False):
        """Keep the event and original question immutable. A retry returns the same item."""
        key = (event["session_id"], event["event_id"])
        with self.connection(write=True) as db:
            previous = db.execute(
                """SELECT suggestion, signature FROM report_requests
                   WHERE session_id=? AND event_id=?""",
                key,
            ).fetchone()
            if previous:
                require(
                    previous["signature"] == event["signature"],
                    "Request identity mismatch.",
                )
                return {"id": previous["suggestion"]}
            require(
                not already_exported,
                "This request already has a saved decision. Reopen its original review queue.",
            )
            entry = self.lookup(db, {"id": event["scenario_id"], "revision": revision})
            require(0 <= index < len(entry["questions"]), "Unknown practice question.")
            question = entry["questions"][index]
            turn = question if not part else question["followUps"][part - 1]
            kind = event["kind"]
            require(kind in CHANGE_LABELS, "Unknown practice request.")
            cursor = db.execute(
                """INSERT INTO suggestions (scenario, revision, question, request, topic, rationale)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    entry["id"],
                    revision,
                    turn["prompt"],
                    CHANGE_LABELS[kind] + " · " + event["event_id"],
                    question["topic"],
                    event["reason"],
                ),
            )
            sid = cursor.lastrowid
            db.execute(
                """INSERT INTO report_requests
                   (suggestion, session_id, event_id, signature, requested_at,
                    kind, question_index, part, owner) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    sid,
                    *key,
                    event["signature"],
                    event["requested_at"],
                    kind,
                    index,
                    part,
                    sid,
                ),
            )
            return {"id": sid}

    def queue(self):
        with self.connection() as db:
            db.execute("BEGIN")
            items = [
                dict(row)
                for row in db.execute("SELECT * FROM suggestions ORDER BY id DESC")
            ]
            edits = {
                row["suggestion"]: dict(row)
                for row in db.execute(
                    """SELECT suggestion, session_id, event_id, question_index, part,
                              kind, requested_at, owner, decided_at, edited_part
                       FROM report_requests"""
                )
            }
            latest = {}
            for item in items:
                edit = edits.get(item["id"])
                if not edit:
                    continue
                item["edit"] = edit
                if item["status"] not in ("pending", "deferred"):
                    continue
                scenario = item["scenario"]
                if scenario not in latest:
                    latest[scenario] = self.latest(db, scenario)
                entry = latest[scenario]
                round_ = entry["questions"][edit["question_index"]]
                edit["revision"] = entry["revision"]
                edit["rubric"] = round_["rubric"]
                edit["targets"] = [
                    {"part": part, "prompt": turn["prompt"], "answer": turn["answer"]}
                    for part, turn in enumerate([round_, *round_["followUps"]])
                    if part in self.edit_parts(edit)
                ]
            return items

    @staticmethod
    def latest(db, scenario):
        row = db.execute(
            "SELECT body FROM revisions WHERE id=? ORDER BY revision DESC LIMIT 1",
            (scenario,),
        ).fetchone()
        return json.loads(row[0])

    @staticmethod
    def edit_parts(edit):
        if edit["kind"] == "follow_up" and not edit["part"]:
            return (1, 2)
        return (edit["part"],)

    def check_sources(self, db, *edits):
        """Check the saved events before merging or approving a library change."""
        history = self.path.parent / "Reports" / "practice.sqlite3"
        require(
            history.is_file()
            and not history.is_symlink()
            and not history.parent.is_symlink(),
            "Reopen the original practice history to review this request.",
        )
        # Keep a read lock on the source snapshot through the catalog commit.
        # A correction leaves the old suggestion available for rejection only.
        db.execute("ATTACH DATABASE ? AS evidence", (str(history),))
        for edit in edits:
            current = db.execute(
                """SELECT 1 FROM evidence.current_sessions s
                   JOIN evidence.change_events c USING(input_id)
                   WHERE s.session_id=? AND s.signature=? AND c.event_id=?""",
                (edit["session_id"], edit["signature"], edit["event_id"]),
            ).fetchone()
            require(current, "The source report changed. Reject this outdated request.")

    def edit_prompt(self, db, data, edit):
        """Copy the latest edition, changing only the reviewed turn."""
        self.check_sources(db, edit)
        entry = self.latest(db, edit["scenario"])
        require(
            number(data, "revision") == entry["revision"],
            "A newer revision exists. Refresh before approving.",
        )
        part = number(data, "part", 0)
        require(part in self.edit_parts(edit), "Select the requested turn.")
        question = entry["questions"][edit["question_index"]]
        turn = question if not part else question["followUps"][part - 1]
        prompt = field(data, "prompt", 600 if part else 800)
        answer = field(data, "answer", 1600 if part else 2400)
        require(
            prompt != turn["prompt"]
            or (edit["kind"] == "difficulty" and answer != turn["answer"]),
            "Revise the question before approving.",
        )
        turn.update(prompt=prompt, answer=answer)
        question["rubric"] = data.get("rubric", question["rubric"])
        question["rubric"] = exercise(question)["rubric"]
        # The bundled sketch and outline refer to the original text.
        question["edited"] = True
        question.pop("sketch", None)
        entry["revision"] += 1
        self.insert_revision(db, entry)
        return entry

    def review(self, data):
        sid = number(data, "suggestion")
        action = field(data, "action", 12)
        with self.connection(write=True) as db:
            active = "SELECT id FROM suggestions WHERE id=? AND status IN ('pending','deferred')"
            require(
                db.execute(active, (sid,)).fetchone(),
                "This suggestion is unavailable or resolved.",
            )
            status = {"defer": "deferred", "reject": "rejected", "merge": "merged"}.get(
                action
            )
            linked = """SELECT e.*, s.scenario FROM report_requests e
                        JOIN suggestions s ON e.suggestion=s.id WHERE s.id=?"""
            edit = db.execute(linked, (sid,)).fetchone()
            merged = result = revision = edited_part = None
            if action == "merge":
                merged = number(data, "target")
                require(
                    merged != sid and db.execute(active, (merged,)).fetchone(),
                    "Select another open suggestion to merge into.",
                )
                target = db.execute(linked, (merged,)).fetchone()
                require(
                    (not edit and not target)
                    or (
                        edit
                        and target
                        and all(
                            edit[k] == target[k]
                            for k in ("scenario", "question_index", "part", "kind")
                        )
                    ),
                    "Merge only matching requests for the same practice turn.",
                )
                if edit:
                    self.check_sources(db, edit, target)
            elif action == "edit":
                require(edit, "Select a requested change.")
                entry = self.edit_prompt(db, data, edit)
                status, result, revision = "approved", entry["id"], entry["revision"]
                edited_part = data["part"]
            elif action in ("new", "revise"):
                require(not edit, "Approve the requested change on its original turn.")
                entry = self.publish(db, data, sid, action)
                status, result, revision = "approved", entry["id"], entry["revision"]
            require(status, "Unknown review decision.")
            db.execute(
                """UPDATE suggestions SET status=?, merged_into=?, result=?, result_revision=?
                   WHERE id=?""",
                (status, merged, result, revision, sid),
            )
            if edit:
                # Flatten duplicate chains without changing the original IDs or
                # merge decisions. A rejection never acquires a result revision.
                db.execute(
                    """UPDATE report_requests SET owner=?, decided_at=CASE WHEN ? THEN CURRENT_TIMESTAMP END,
                              edited_part=? WHERE owner=?""",
                    (
                        merged or sid,
                        status in ("approved", "rejected"),
                        edited_part,
                        sid,
                    ),
                )
            return {"status": status, "result": result, "revision": revision}

    def publish(self, db, data, sid, action):
        question = exercise(data.get("question"))
        if action == "new":
            title = field(data, "title", 100)
            self.check_title(db, title)
            entry = {
                "id": f"custom-{sid}",
                "revision": 1,
                "title": title,
                "summary": field(data, "summary", 350),
                "questions": [question],
            }
        else:
            entry = self.lookup(db, data)
            latest = db.execute(
                "SELECT MAX(revision) FROM revisions WHERE id=?", (entry["id"],)
            ).fetchone()[0]
            require(
                latest == entry["revision"],
                "A newer revision exists. Refresh before approving.",
            )
            entry["revision"] += 1
            entry["questions"].append(question)
        self.insert_revision(db, entry)
        return entry
