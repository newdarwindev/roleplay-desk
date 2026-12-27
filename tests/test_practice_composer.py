"""Offline validation and persistence for composed hypothetical interviews."""

import tempfile
import unittest
from pathlib import Path

from src.practice_library import Library


def round_(topic, number):
    return {
        "topic": topic,
        "prompt": f"How would you design fictional flow {number}?",
        "answer": f"Start with a stable key for fictional flow {number}, then check its state before retrying.",
        "followUps": [
            {
                "prompt": f"What if fictional flow {number} times out?",
                "answer": "Check the existing operation before retrying it.",
            },
            {
                "prompt": f"How does fictional flow {number} handle a spike?",
                "answer": "Bound concurrency and watch the oldest queued item.",
            },
        ],
        "rubric": ["Names a stable key", "Explains safe retry behavior"],
    }


def composed():
    return {
        "title": "Fictional exhibit interview",
        "summary": "Practice a fictional exhibit caption system.",
        "minutes": 45,
        "questions": [round_("Intake", 1), round_("Recovery", 2)],
    }


class PracticeComposerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.library = Library(Path(temp.name) / "private")

    def test_saves_complete_hypothetical_as_separate_first_revision(self):
        original = self.library.scenario({"id": "ai-system-design", "revision": 1})
        pending_before = self.library.catalog()["pending"]
        result = self.library.compose(composed())
        saved = self.library.scenario({"id": result["id"], "revision": 1})
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["minutes"], 45)
        self.assertNotIn("project", saved)
        self.assertEqual(saved["questions"], composed()["questions"])
        self.assertEqual(self.library.catalog()["pending"], pending_before)
        self.assertEqual(
            self.library.scenario({"id": "ai-system-design", "revision": 1}), original
        )
        self.assertEqual(Library(self.library.path.parent).scenario(result), saved)

    def test_supports_every_duration_and_uses_unique_ids(self):
        ids = []
        for minutes in (30, 45, 60):
            data = composed()
            data["title"] = f"Fictional interview {minutes}"
            data["minutes"] = minutes
            ids.append(self.library.compose(data)["id"])
        self.assertEqual(len(set(ids)), 3)

    def test_allows_one_round_or_repeated_topics_and_follow_ups(self):
        for count in (1, 13):
            with self.subTest(count=count):
                data = composed()
                data["title"] = f"Retry practice {count}"
                data["questions"] = [round_("Retry", index) for index in range(count)]
                for item in data["questions"]:
                    item["followUps"][0]["prompt"] = "What if it times out?"
                ref = self.library.compose(data)
                self.assertEqual(
                    self.library.scenario(ref)["questions"], data["questions"]
                )

    def test_rejects_invalid_duration_round_count_and_question_content(self):
        invalid = []
        for minutes in (15, 90, True, "45"):
            item = composed()
            item["minutes"] = minutes
            invalid.append(item)
        for questions in ([], None, "unexpected", [None]):
            item = composed()
            item["questions"] = questions
            invalid.append(item)
        item = composed()
        item["questions"][1]["followUps"] = [item["questions"][1]["followUps"][0]]
        invalid.append(item)
        item = composed()
        item["questions"][0]["rubric"] = ["Only one"]
        invalid.append(item)
        item = composed()
        item["questions"][1]["followUps"][1]["prompt"] = item["questions"][1]["prompt"]
        invalid.append(item)
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.library.compose(item)
        self.assertEqual(
            [entry["title"] for entry in self.library.catalog()["entries"]][-1],
            "AI System Design: Mock",
        )

    def test_rejects_duplicate_title_and_payload_over_utf8_limit(self):
        item = composed()
        item["title"] = "AI System Design: Mock"
        with self.assertRaisesRegex(ValueError, "title"):
            self.library.compose(item)
        item = composed()
        item["padding"] = "x" * 65536
        with self.assertRaisesRegex(ValueError, "65536"):
            self.library.compose(item)
        item = composed()
        item["questions"] = []
        for index in range(12):
            item["questions"].append(
                {
                    "topic": f"Topic {index}",
                    "prompt": f"Main question {index} " + "é" * 290,
                    "answer": "A" * 2400,
                    "followUps": [
                        {
                            "prompt": f"Follow-up {index}A " + "é" * 290,
                            "answer": "B" * 1600,
                        },
                        {
                            "prompt": f"Follow-up {index}B " + "é" * 290,
                            "answer": "C" * 1600,
                        },
                    ],
                    "rubric": ["criterion one", "criterion two"],
                }
            )
        with self.assertRaises(ValueError):
            self.library.compose(item)


if __name__ == "__main__":
    unittest.main()
