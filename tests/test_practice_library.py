"""Practice catalog and review decisions, isolated from recorder state."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.practice_library import GENERIC, LANES, Library, starter_sets

STARTER = {"id": GENERIC, "revision": 1}
REQUEST = {
    **STARTER,
    "index": 1,
    "part": 2,
    "request": "Design a transcription queue for fictional museum exhibits.",
}
EXERCISE = {
    "topic": "Caption jobs",
    "prompt": "How do we schedule one caption job per exhibit?",
    "answer": "Key each job by exhibit ID and source version. Record its state before dispatch.",
    "followUps": [
        {
            "prompt": "What happens after a timeout?",
            "answer": "Check the existing operation first.",
        },
        {
            "prompt": "How would you handle a surge?",
            "answer": "Limit workers and monitor queue age.",
        },
    ],
    "rubric": ["Names a stable job key", "Explains backpressure"],
}
APPROVE = {
    "action": "new",
    "title": "Museum captions",
    "summary": "Design the caption workflow for a museum.",
    "question": EXERCISE,
}


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "private"
        self.library = Library(self.directory)

    def submit(self, **edits):
        return self.library.suggest(REQUEST | edits)["id"]

    def test_initial_catalog_and_content_contract(self):
        catalog = self.library.catalog()
        self.assertEqual(catalog["pending"], 0)
        entries = catalog["entries"]
        self.assertEqual(
            [e["title"] for e in entries],
            ["AI System Design: Mock"],
        )
        self.assertEqual([e["count"] for e in entries], [4])
        prompts = set()
        for entry, original in zip(entries, starter_sets()):
            self.assertNotIn("questions", entry)
            self.assertEqual(self.library.scenario(entry), original)
            for q in original["questions"]:
                self.assertNotIn("evidence", q)
                self.assertNotIn("project", entry)
                self.assertEqual(len(q["rubric"]), 3)
                self.assertEqual(len(q["followUps"]), 2)
                for turn in [q, *q["followUps"]]:
                    self.assertGreater(len(turn["answer"].split()), 12)
                    self.assertNotIn(turn["prompt"], prompts)
                    prompts.add(turn["prompt"])
        self.assertEqual(len(prompts), 12)
        generic = self.library.scenario({"id": GENERIC, "revision": 1})
        self.assertEqual(tuple(q["topic"] for q in generic["questions"]), LANES)

    def test_capture_canonical_follow_up_and_keep_only_proposal_fields(self):
        first = self.submit(
            topic="Jobs",
            rationale="Need recovery practice",
            question="wrong",
            transcript="ignored",
        )
        self.submit(index=0, part=0)
        self.assertEqual(self.directory.stat().st_mode & 0o077, 0)
        self.assertEqual(self.library.path.stat().st_mode & 0o077, 0)
        restored = Library(self.directory)
        second, saved = restored.queue()
        self.assertEqual(saved["id"], first)
        self.assertEqual(saved["scenario"], GENERIC)
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["status"], "pending")
        self.assertEqual(
            (saved["topic"], saved["rationale"]), ("Jobs", "Need recovery practice")
        )
        self.assertNotIn("transcript", saved)
        questions = restored.scenario(STARTER)["questions"]
        self.assertEqual(saved["question"], questions[1]["followUps"][1]["prompt"])
        self.assertEqual(second["question"], questions[0]["prompt"])
        self.assertEqual((second["topic"], second["rationale"]), ("", ""))
        self.assertEqual(restored.catalog()["pending"], 2)
        self.assertEqual(len(restored.catalog()["entries"]), 1)

    def test_reject_invalid_context_or_blank_input_without_saving(self):
        for data in (
            {"revision": True},
            {"index": -1},
            {"index": 6},
            {"part": 3},
            {"part": "1"},
            {"revision": 2},
            {"id": "nonexistent"},
            {"request": "\t "},
            {"request": 3},
            {"request": "x" * 801},
            {"topic": []},
            {"rationale": "bad\0text"},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.submit(**data)
        self.assertEqual(self.library.queue(), [])

    def test_approval_creates_a_selectable_scenario_and_preserves_all_revisions(self):
        original = list(starter_sets())
        sid = self.submit()
        result = self.library.review(
            {
                **APPROVE,
                "suggestion": sid,
            }
        )
        self.assertEqual(result["status"], "approved")
        catalog = self.library.catalog()
        self.assertEqual(catalog["pending"], 0)
        self.assertEqual(len(catalog["entries"]), 2)
        created = catalog["entries"][-1]
        self.assertEqual(created["id"], result["result"])
        self.assertNotIn("project", created)
        self.assertEqual(self.library.scenario(created)["questions"], [EXERCISE])
        for entry in [created, STARTER]:
            old = self.library.scenario(entry)
            decision = self.library.review(
                {
                    **entry,
                    "suggestion": self.submit(),
                    "action": "revise",
                    "question": EXERCISE,
                }
            )
            self.assertEqual(decision["revision"], 2)
            reopened = Library(self.directory)
            self.assertEqual(reopened.scenario(entry), old)
            revision = reopened.scenario(entry | {"revision": 2})
            self.assertEqual(revision["questions"], [*old["questions"], EXERCISE])
        for item in original:
            self.assertEqual(reopened.scenario(item), item)
        self.assertEqual(reopened.queue()[-1]["result"], created["id"])

    def test_concurrent_review_cannot_fork_or_overwrite(self):
        def revise(sid):
            try:
                return self.library.review(
                    {
                        **STARTER,
                        "suggestion": sid,
                        "action": "revise",
                        "question": EXERCISE,
                    }
                )["status"]
            except ValueError as exc:
                self.assertIn("newer revision", str(exc))
                return "stale"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(
                pool.map(revise, [self.submit(), self.submit()]), ["approved", "stale"]
            )
        self.assertEqual(self.library.catalog()["pending"], 1)
        self.assertEqual(self.library.catalog()["entries"][0]["revision"], 2)

    def test_merge_defer_reject_and_preserve_audit_history(self):
        first, second = self.submit(), self.submit()
        self.library.review({"suggestion": first, "action": "defer"})
        self.assertEqual(self.library.queue()[1]["status"], "deferred")
        for target in (second, 404):
            with self.assertRaises(ValueError):
                self.library.review(
                    {"suggestion": second, "action": "merge", "target": target}
                )
        self.library.review({"suggestion": second, "action": "merge", "target": first})
        duplicate = self.library.queue()[0]
        self.assertEqual(
            (duplicate["status"], duplicate["merged_into"]), ("merged", first)
        )
        with self.assertRaises(ValueError):
            self.library.review(
                {"suggestion": first, "action": "merge", "target": second}
            )
        self.library.review({"suggestion": first, "action": "reject"})
        self.assertEqual(self.library.catalog()["pending"], 0)
        self.assertEqual(len(self.library.catalog()["entries"]), 1)
        for sid in (first, second):
            with self.assertRaises(ValueError):
                self.library.review({**APPROVE, "suggestion": sid})

    def test_failed_approval_is_atomic_and_can_be_retried(self):
        sid = self.submit()
        invalid = [
            {"action": "other"},
            {"title": " AI System Design: Mock "},
            {"summary": ""},
            {"question": {}},
            {"question": EXERCISE | {"rubric": ["one"]}},
            {"question": EXERCISE | {"followUps": EXERCISE["followUps"][:1] * 2}},
            {"question": EXERCISE | {"answer": None}},
        ]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.library.review(APPROVE | {"suggestion": sid} | change)
            self.assertEqual(self.library.catalog()["pending"], 1)
            self.assertEqual(len(self.library.catalog()["entries"]), 1)
        self.library.review(APPROVE | {"suggestion": sid})
        with self.assertRaises(ValueError):
            self.library.review(APPROVE | {"suggestion": sid})
