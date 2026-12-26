import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import practice_review
from scripts.questions import choose

SID = "20261224-123456-007"


class PracticeReviewTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.folder = self.home / SID
        self.folder.mkdir()
        (self.folder / "original.mp4").write_bytes(b"synthetic media marker")
        (self.folder / "captions.jsonl").write_text(
            json.dumps({"role": "STATUS", "text": "Session ended", "at": 99})
        )

    def receipt(self, mode="short", **extra):
        data = {
            "session": SID,
            "phase": "captured",
            "mode": mode,
            "transport": "https",
            "sha256": "a" * 64,
            "targets": ["drive", "slack"],
            "question_id": "004" if mode == "short" else None,
        }
        data.update(extra)
        (self.folder / "check.json").write_text(json.dumps(data))
        return data

    def test_short_draft_is_explicit_review_only_and_uses_media_duration(self):
        self.receipt()
        timing = (64.25, [["interviewer", 0.0, 2.5], ["candidate", 4.0, 9.0]])
        with patch.object(practice_review, "_timing", return_value=timing):
            record = practice_review.draft(self.home, SID, ZoneInfo("Asia/Tbilisi"))
        self.assertEqual(record["scenario_id"], "mic-check")
        self.assertEqual(record["started_at"], "2026-12-24T12:34:56.007000+04:00")
        self.assertEqual(record["stopped_at"], "2026-12-24T12:36:00.257000+04:00")
        self.assertEqual(record["intervals"], timing[1])
        self.assertFalse(record["timing_reviewed"])
        self.assertEqual(record["questions"][0]["question_id"], "004")
        self.assertEqual(record["questions"][0]["attempts"][0]["at"], 4.0)
        self.assertFalse(record["questions"][0]["attempts"][0]["reliable"])
        self.assertNotIn("targets", record)
        self.assertNotIn("profile", record)

    def test_invalid_or_non_practice_receipt_is_rejected_before_media(self):
        for mode in ("real", "manual"):
            self.receipt(mode=mode)
            with patch.object(practice_review, "_timing") as timing:
                with self.assertRaises(ValueError):
                    practice_review.draft(self.home, SID, ZoneInfo("UTC"))
                timing.assert_not_called()
        self.receipt(mode="short", phase="ready")
        with patch.object(practice_review, "_timing") as timing:
            with self.assertRaises(ValueError):
                practice_review.draft(self.home, SID, ZoneInfo("UTC"))
            timing.assert_not_called()

    def test_short_receipt_requires_a_known_bank_id_before_reading_media(self):
        for question_id in (None, 4, "999"):
            self.receipt(question_id=question_id)
            with patch.object(practice_review, "_timing") as timing:
                with self.subTest(qid=question_id), self.assertRaises(ValueError):
                    practice_review.draft(self.home, SID, ZoneInfo("UTC"))
                timing.assert_not_called()

    def test_ambiguous_receipt_or_linked_media_fails_before_inspection(self):
        receipt = json.dumps(self.receipt())
        path = self.folder / "check.json"
        path.write_text('{"mode":"real",' + receipt[1:])
        with patch.object(practice_review, "_timing") as timing:
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                practice_review.draft(self.home, SID, ZoneInfo("UTC"))
            path.write_text(receipt)
            media = self.folder / "original.mp4"
            media.unlink()
            media.symlink_to(self.folder / "captions.jsonl")
            with self.assertRaisesRegex(ValueError, "two-track"):
                practice_review.draft(self.home, SID, ZoneInfo("UTC"))
            timing.assert_not_called()

    def test_strict_sid_and_session_paths(self):
        self.receipt()
        with self.assertRaises(ValueError):
            practice_review.draft(self.home, "../" + SID, ZoneInfo("UTC"))
        other = self.home / "20261224-123456-008"
        other.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaises(ValueError):
            practice_review.draft(self.home, other.name, ZoneInfo("UTC"))

    def test_short_hydration_uses_only_completed_candidate_caption(self):
        item = choose("004")
        self.receipt()
        (self.folder / "captions.jsonl").write_text(
            "\n".join(
                json.dumps(row)
                for row in (
                    {
                        "role": "INTERVIEWER",
                        "source": 0,
                        "at": 1,
                        "text": item["question"],
                    },
                    {"role": "YOU", "source": 0, "at": 2, "text": "not microphone"},
                    {
                        "role": "YOU",
                        "source": 1,
                        "at": 4,
                        "text": "A reviewed practice answer.",
                    },
                    {"role": "STATUS", "at": 20, "text": "Session ended"},
                )
            )
        )
        with patch.object(
            practice_review,
            "_timing",
            return_value=(20.0, [["candidate", 4.0, 8.0]]),
        ):
            record = practice_review.draft(self.home, SID, ZoneInfo("UTC"))
        record["questions"][0]["revisions"].append(
            {
                "revision_id": "custom",
                "kind": "scripted",
                "source_ref": "reviewer/custom",
                "reviewed": True,
            }
        )
        record["questions"][0]["disposition"] = "keep"
        record["questions"][0]["revisions"][0]["reviewed"] = True
        attempt = record["questions"][0]["attempts"][0]
        attempt["reliable"] = True
        hydrated = practice_review.hydrate(self.home, record)
        question = hydrated["questions"][0]
        bank = next(
            row for row in question["revisions"] if row["revision_id"] == "bank"
        )
        self.assertEqual(bank["reference"], item["answer"])
        self.assertEqual(attempt["transcript"], "A reviewed practice answer.")
        self.assertEqual(question["revisions"][-1]["revision_id"], "custom")
        self.assertNotIn("not microphone", attempt["transcript"])

    def test_unscorable_drafts_and_reviewer_supplied_text_do_not_read_captions(self):
        self.receipt()
        with patch.object(practice_review, "_timing", return_value=(20.0, [])):
            record = practice_review.draft(self.home, SID, ZoneInfo("UTC"))
        q = record["questions"][0]
        attempt = q["attempts"][0]
        with patch.object(practice_review, "_transcript") as read:
            for decision, reviewed, reliable in [
                (None, True, True),
                ("scrap", True, True),
                ("keep", False, True),
                ("keep", True, False),
            ]:
                q["disposition"] = decision
                q["revisions"][0]["reviewed"] = reviewed
                attempt["reliable"] = reliable
                practice_review.hydrate(self.home, record)
                self.assertNotIn("transcript", attempt)
            attempt.update(reliable=True, transcript="Corrected from playback")
            practice_review.hydrate(self.home, record)
            self.assertEqual(attempt["transcript"], "Corrected from playback")
            read.assert_not_called()

    def test_missing_or_invalid_captions_stay_unscored_and_longer_is_free_form(self):
        self.receipt()
        record = {
            "mode": "short",
            "session_id": SID,
            "questions": [
                {
                    "question_id": "004",
                    "revisions": [
                        {
                            "revision_id": "bank",
                            "kind": "scripted",
                            "source_ref": "bank/004",
                        }
                    ],
                    "attempts": [
                        {
                            "attempt_id": "reply-1",
                            "revision_id": "bank",
                            "reliable": False,
                        }
                    ],
                }
            ],
        }
        question = record["questions"][0]
        question["disposition"] = "keep"
        question["revisions"][0]["reviewed"] = True
        question["attempts"][0]["reliable"] = True
        captions = self.folder / "captions.jsonl"
        for malformed in ("not JSON", "[]", "{}", None):
            if malformed is None:
                captions.unlink()
            else:
                captions.write_text(malformed)
            self.assertIs(practice_review.hydrate(self.home, record), record)
            self.assertNotIn("transcript", question["attempts"][0])

        self.receipt(mode="longer")
        with patch.object(
            practice_review,
            "_timing",
            return_value=(
                20.0,
                [["candidate", 2.0, 5.0], ["candidate", 9.0, 11.0]],
            ),
        ):
            longer = practice_review.draft(self.home, SID, ZoneInfo("UTC"))
        self.assertEqual(
            [row["question_id"] for row in longer["questions"]],
            ["compatibility", "missing-fields"],
        )
        self.assertEqual(
            [row["attempts"][0]["at"] for row in longer["questions"]], [2.0, 9.0]
        )
        self.assertEqual(
            [row["attempts"][0]["attempt_id"] for row in longer["questions"]],
            ["reply-1", "reply-2"],
        )
        self.assertTrue(
            all(
                row["revisions"][0]["kind"] == "free-form"
                for row in longer["questions"]
            )
        )
        self.assertIs(practice_review.hydrate(self.home, longer), longer)

    def test_hydrate_rejects_swapped_question_identity(self):
        self.receipt()
        record = {
            "mode": "short",
            "session_id": SID,
            "questions": [
                {
                    "question_id": "005",
                    "revisions": [],
                    "attempts": [],
                }
            ],
        }
        with self.assertRaises(ValueError):
            practice_review.hydrate(self.home, record)

    def test_silencedetect_timing_uses_track_offsets_and_closes_open_silence(self):
        probe = SimpleNamespace(
            stdout=json.dumps(
                {
                    "format": {"duration": "15"},
                    "streams": [
                        {"codec_type": "audio", "start_time": "1", "duration": "5"},
                        {"codec_type": "audio", "start_time": "2", "duration": "8"},
                    ],
                }
            ),
            stderr="",
        )
        results = [
            probe,
            SimpleNamespace(
                stdout="",
                stderr="silence_start: 1.000000\n",
            ),
            SimpleNamespace(
                stdout="",
                stderr=(
                    "silence_start: 0.000000\n"
                    "silence_end: 1.000000 | silence_duration: 1.000000\n"
                    "silence_start: 7.000000\n"
                ),
            ),
        ]
        with (
            patch.object(practice_review, "_tool", side_effect=lambda name: name),
            patch.object(practice_review, "_run", side_effect=results),
        ):
            duration, intervals = practice_review._timing(self.folder / "original.mp4")
        self.assertEqual(duration, 15.0)
        self.assertEqual(
            intervals, [["interviewer", 1.0, 2.0], ["candidate", 3.0, 9.0]]
        )

    def test_session_end_crosses_daylight_saving_by_elapsed_duration(self):
        sid = "20260308-013000-000"
        folder = self.home / sid
        folder.mkdir()
        (folder / "check.json").write_text(
            json.dumps(
                {
                    "session": sid,
                    "phase": "captured",
                    "mode": "short",
                    "transport": "https",
                    "question_id": "004",
                }
            )
        )
        (folder / "original.mp4").write_bytes(b"synthetic media marker")
        with patch.object(
            practice_review,
            "_timing",
            return_value=(7200.0, []),
        ):
            record = practice_review.draft(self.home, sid, ZoneInfo("America/New_York"))
        self.assertEqual(record["started_at"], "2026-03-08T01:30:00-05:00")
        self.assertEqual(record["stopped_at"], "2026-03-08T04:30:00-04:00")


if __name__ == "__main__":
    unittest.main()
