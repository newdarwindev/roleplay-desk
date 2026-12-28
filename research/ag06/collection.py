"""Single-writer handoff to the owner runner, with no transport or secrets.

Only validated evaluation data, hashed response IDs, and worker readbacks
cross this boundary. A claimed request cannot be reclaimed on restart.
"""

import json
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .budget import meter_payload, parse_time, prepare, readback, reconcile, text, usd
from .files import FLOOR, ROOT, digest, encode, require
from .intake import plain


def now():
    return datetime.now(timezone.utc)


def stamp(at):
    return at.isoformat().replace("+00:00", "Z")


class Collection:
    """A private, crash-safe queue for one pre-approved fixed comparison."""

    def __init__(self, directory, manifest, approval, plan):
        directory = Path(directory).resolve(strict=True)
        require(
            directory.is_dir()
            and ROOT != directory
            and ROOT not in directory.parents
            and directory.stat().st_mode & 0o077 == 0,
            "Use a private collection directory outside the checkout.",
        )
        require(
            plan == prepare(manifest, approval, parse_time(plan["planned_at"])),
            "Invalid collection plan.",
        )
        self.plan = json.loads(encode(plan))
        self.identity = digest(plan)
        self.run = plan["run"]
        self.path = directory / "ag06-journal.sqlite3"
        if not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=False)
        require(
            self.path.is_file()
            and not self.path.is_symlink()
            and self.path.stat().st_mode & 0o077 == 0,
            "Use an owner-private journal.",
        )
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS plans (
                sequence INTEGER PRIMARY KEY, run TEXT UNIQUE NOT NULL,
                sha TEXT NOT NULL, cumulative TEXT NOT NULL, committed BLOB NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                run TEXT NOT NULL, ordinal INTEGER NOT NULL, state TEXT NOT NULL,
                started TEXT NOT NULL, next_at TEXT NOT NULL,
                receipt TEXT UNIQUE, body BLOB, readback BLOB, PRIMARY KEY(run, ordinal))""")
            self.bind(db, approval.get("prior_attempts", []))

    def bind(self, db, prior_attempts):
        """Serialize whole-batch commitments, including reservations from other runs."""
        existing = db.execute(
            "SELECT sha FROM plans WHERE run=?", (self.run,)
        ).fetchone()
        if existing:
            require(
                existing["sha"] == self.identity,
                "This run name already identifies a different plan.",
            )
            return
        previous = db.execute(
            "SELECT * FROM plans ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        prior = usd(self.plan["prior_usd"])
        if previous:
            require(
                not db.execute(
                    "SELECT 1 FROM attempts WHERE state != 'verified' LIMIT 1"
                ).fetchone(),
                "A previous run has unresolved exposure.",
            )
            require(
                prior >= usd(previous["cumulative"]),
                "Missing prior reservation in the same collection.",
            )
            declared = {digest(row) for row in prior_attempts}
            for row in json.loads(previous["committed"]):
                require(
                    digest(row) in declared,
                    "Missing prior attempts in the same collection.",
                )
        cumulative = prior + usd(self.plan["max_usd"])
        committed = prior_attempts + [
            dict(
                model=job["model"],
                cohort=job["cohort"],
                request_sha256=job["request_sha256"],
                attempts=1 + job["retries"],
            )
            for job in self.plan["jobs"]
        ]
        db.execute(
            "INSERT INTO plans (run,sha,cumulative,committed) VALUES (?,?,?,?)",
            (self.run, self.identity, text(cumulative), encode(committed)),
        )

    def commitments(self):
        """Return conservative carry-forward fields for the next approval."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM plans ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            return dict(
                prior_usd=row["cumulative"], prior_attempts=json.loads(row["committed"])
            )

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA fullfsync=ON")
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    def latest(self, db):
        return db.execute(
            "SELECT * FROM attempts WHERE run=? ORDER BY ordinal DESC LIMIT 1",
            (self.run,),
        ).fetchone()

    def _payload(self, row):
        item = json.loads(row["body"])
        return meter_payload(
            self.plan["run"], item["model"], row["receipt"], item["tokens"]
        )

    def claim(self):
        """Commit exposure before handing out one job. No retry on ambiguity."""
        with self.transaction() as db:
            require(digest(self.plan) == self.identity, "Plan changed after binding.")
            current = db.execute(
                "SELECT sha FROM plans ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            require(
                current and current["sha"] == self.identity,
                "A later batch superseded this plan.",
            )
            previous = self.latest(db)
            index = 0 if previous is None else previous["ordinal"] + 1
            require(index < len(self.plan["jobs"]), "No further approved requests.")
            ready = parse_time(self.plan["planned_at"])
            last = db.execute(
                "SELECT next_at FROM attempts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if last:
                ready = max(ready, parse_time(last["next_at"]))
            if previous:
                require(
                    previous["state"] == "verified",
                    "Stop and reconcile previous attempt.",
                )
                readback(self._payload(previous), json.loads(previous["readback"]))
                ready = max(ready, parse_time(json.loads(previous["body"])["ended_at"]))
            job = self.plan["jobs"][index]
            started = now()
            require(
                ready <= started
                and started + timedelta(seconds=job["minimum_interval_s"])
                <= parse_time(self.plan["stop_before"]),
                "Wait for rate capacity or stop at the time boundary.",
            )
            allocated = sum(
                f.stat().st_blocks * 512
                for f in self.path.parent.iterdir()
                if f.is_file()
            )
            free = shutil.disk_usage(self.path.parent).free
            # The first measured footprint includes SQLite pages and indexing.
            # Project growth conservatively and preserve the separate free floor.
            unit = max(
                40960, (self.path.stat().st_blocks * 512 * 5) // (4 * max(1, index))
            )
            require(
                free >= FLOOR + unit * (len(self.plan["jobs"]) - index),
                "Insufficient measured collection capacity.",
            )
            db.execute(
                "INSERT INTO attempts (run,ordinal,state,started,next_at) VALUES (?,?, 'claimed', ?,?)",
                (
                    self.run,
                    index,
                    stamp(started),
                    stamp(started + timedelta(seconds=job["minimum_interval_s"])),
                ),
            )
        return dict(
            job=json.loads(encode(job)),
            ordinal=index,
            started_at=stamp(started),
            allocated_bytes=allocated,
            free_bytes=free,
        )

    def record(self, ordinal, model, status, *, text=None, receipt=None, tokens=None):
        """Store an inert sanitized response before any meter submission."""
        with self.transaction() as db:
            claim = self.latest(db)
            require(
                claim and claim["state"] == "claimed" and ordinal == claim["ordinal"],
                "No matching open claim.",
            )
            job = self.plan["jobs"][ordinal]
            require(
                model == job["model"],
                "Unexpected model. Hold reservation for reconciliation.",
            )
            ended = now()
            require(ended >= parse_time(claim["started"]), "Clock moved backwards.")
            item = dict(
                trial=job["trial"],
                model=model,
                status=status,
                started_at=claim["started"],
                ended_at=stamp(ended),
            )
            if status in ("failed", "timeout", "rate-limit"):
                require(
                    text is None and receipt is None and tokens is None,
                    "No private failure details are permitted.",
                )
                state = "stopped"
            else:
                require(
                    status in ("answered", "abstained"), "Unsupported response status."
                )
                meter_payload(self.plan["run"], model, receipt, tokens)
                if (status == "answered" and not plain(text, 6000)) or (
                    status == "abstained" and text is not None
                ):
                    # A successful but unsafe response still has chargeable usage.
                    # Drop all content and stop after its receipt is reconciled.
                    item["status"], text = "withheld", None
                item.update(text=text, receipt=receipt, tokens=tokens)
                state = "pending"
            try:
                db.execute(
                    "UPDATE attempts SET state=?,receipt=?,body=? WHERE run=? AND ordinal=?",
                    (state, receipt, encode(item), self.run, ordinal),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Receipt already recorded. Reconcile.") from exc

    def pending(self):
        """Return only the exact, replayable meter input, never the response."""
        with self.transaction() as db:
            row = self.latest(db)
            return self._payload(row) if row and row["state"] == "pending" else None

    def acknowledge(self, result):
        """Persist verified readback before allowing another claim."""
        with self.transaction() as db:
            row = self.latest(db)
            require(row and row["state"] == "pending", "No pending receipt.")
            readback(self._payload(row), result)
            state = (
                "stopped"
                if json.loads(row["body"])["status"] == "withheld"
                else "verified"
            )
            db.execute(
                "UPDATE attempts SET state=?,readback=? WHERE run=? AND ordinal=?",
                (state, encode(result), self.run, row["ordinal"]),
            )

    def export(self):
        """Emit an ordered import packet after checking the complete stored prefix."""
        entries = []
        with self.transaction() as db:
            for row in db.execute(
                "SELECT * FROM attempts WHERE run=? ORDER BY ordinal", (self.run,)
            ):
                require(
                    row["state"] in ("verified", "stopped"), "Unreconciled exposure."
                )
                item = json.loads(row["body"])
                if row["readback"] is not None:
                    item["meter"] = json.loads(row["readback"])
                entries.append(item)
        batch = dict(plan_sha256=self.identity, observations=entries)
        reconcile(self.plan, batch)
        return batch
