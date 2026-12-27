import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from scripts.practice_metrics import score_words, session_days

UTC = timezone(timedelta(0))


class WordScoreTests(unittest.TestCase):
    def test_normalizes_case_punctuation_spacing_and_apostrophes(self):
        result = score_words("Don’t stop, café!", "DON'T   STOP cafe\u0301")
        self.assertTrue(result["scorable"])
        self.assertEqual(result["ref_words"], 3)
        self.assertEqual(result["correct"], 3)
        self.assertEqual(result["wer"], 0)

    def test_counts_minimum_alignment_operations(self):
        result = score_words("a b c", "a x c extra")
        self.assertEqual(
            (
                result["ref_words"],
                result["correct"],
                result["substitutions"],
                result["deletions"],
                result["insertions"],
            ),
            (3, 2, 1, 0, 1),
        )
        self.assertAlmostEqual(result["accuracy"], 2 / 3)
        self.assertAlmostEqual(result["wer"], 2 / 3)
        self.assertNotIn("transcript", result)

    def test_variants_are_explicit_and_keep_canonical_reference_count(self):
        result = score_words(
            "Use New York office",
            "Use NYC office",
            variants={"New York": ["NYC"]},
        )
        self.assertEqual(result["ref_words"], 4)
        self.assertEqual(result["correct"], 4)
        self.assertEqual(result["wer"], 0)
        self.assertGreater(score_words("New York", "NYC")["wer"], 0)

    def test_variant_matches_are_positioned_and_do_not_rewrite_exact_words(self):
        result = score_words(
            "New York NYC",
            "NYC NYC",
            variants={"New York": ["NYC"], "NYC": ["NYC"]},
        )
        self.assertEqual((result["correct"], result["wer"]), (3, 0))

    def test_multiword_variant_and_unmatched_canonical(self):
        result = score_words(
            "call New York today",
            "call Big Apple today",
            variants={"New York": ["Big Apple"]},
        )
        self.assertEqual((result["correct"], result["wer"]), (4, 0))
        unmatched = score_words("hello", "alias", variants={"elsewhere": ["alias"]})
        self.assertEqual((unmatched["correct"], unmatched["substitutions"]), (0, 1))

    def test_repeats_and_large_insertion_rate(self):
        repeated = score_words("go go", "go")
        self.assertEqual((repeated["correct"], repeated["deletions"]), (1, 1))
        inserted = score_words("hi", "hi one two three")
        self.assertEqual((inserted["insertions"], inserted["wer"]), (3, 3.0))

    def test_unscored_cases_have_no_metrics(self):
        for result, exclusion in [
            (score_words(None, "hello"), "missing_reference"),
            (score_words("hello", None), "missing_transcript"),
            (score_words("  ", "hello"), "missing_reference"),
            (score_words("hello", " \t"), "missing_transcript"),
            (score_words("hello", "hello", reliable=False), "unreliable_transcript"),
            (score_words("hello", "hello", kind="free-form"), "free_form"),
        ]:
            self.assertFalse(result["scorable"])
            self.assertEqual(result["exclusion"], exclusion)
            self.assertTrue(
                all(
                    result[key] is None
                    for key in (
                        "ref_words",
                        "correct",
                        "substitutions",
                        "deletions",
                        "insertions",
                        "accuracy",
                        "wer",
                    )
                )
            )

    def test_score_arguments_are_validated(self):
        with self.assertRaises(ValueError):
            score_words("a", "a", kind="unknown")
        with self.assertRaises(ValueError):
            score_words("a", "a", reliable=1)
        for variants in ({}, {"a": [""]}):
            with self.assertRaises(ValueError):
                score_words("a", "a", variants=variants)


class SessionDayTests(unittest.TestCase):
    def test_unions_overlaps_and_subtracts_pause_setup_and_idle(self):
        utc = UTC
        start = datetime(2024, 1, 1, 0, 0, tzinfo=utc)
        stop = datetime(2024, 1, 1, 0, 10, tzinfo=utc)
        intervals = [
            ("interviewer", start, start.replace(minute=5)),
            ("candidate", start.replace(minute=3), start.replace(minute=8)),
            ("candidate", start.replace(minute=7), stop),
            ("pause", start.replace(minute=4), start.replace(minute=5)),
            ("setup", start.replace(minute=0, second=30), start.replace(minute=1)),
            ("idle", start.replace(minute=9), stop),
        ]
        result = session_days(start, stop, intervals, ZoneInfo("UTC"))["2024-01-01"]
        self.assertEqual(
            result,
            {
                "elapsed_seconds": 600.0,
                "active_seconds": 450.0,
                "speaking_seconds": 300.0,
            },
        )

    def test_splits_local_days_using_dst_length(self):
        zone = ZoneInfo("America/New_York")
        start = datetime(2024, 3, 10, 4, 30, tzinfo=UTC)
        stop = datetime(2024, 3, 11, 5, 30, tzinfo=UTC)
        result = session_days(start, stop, [("candidate", start, stop)], zone)
        self.assertEqual(result["2024-03-09"]["elapsed_seconds"], 1800.0)
        self.assertEqual(result["2024-03-10"]["elapsed_seconds"], 82800.0)
        self.assertEqual(result["2024-03-11"]["elapsed_seconds"], 5400.0)
        self.assertEqual(result["2024-03-10"]["speaking_seconds"], 82800.0)

    def test_fall_back_day_and_exact_midnight_stop(self):
        zone = ZoneInfo("America/New_York")
        start = datetime(2024, 11, 3, 3, 30, tzinfo=UTC)
        stop = datetime(2024, 11, 3, 7, 30, tzinfo=UTC)
        result = session_days(start, stop, [("candidate", start, stop)], zone)
        self.assertEqual(result["2024-11-02"]["elapsed_seconds"], 1800.0)
        self.assertEqual(result["2024-11-03"]["elapsed_seconds"], 12600.0)
        midnight_stop = datetime(2024, 11, 4, 5, 0, tzinfo=UTC)
        midnight_result = session_days(stop, midnight_stop, [], zone)
        self.assertEqual(list(midnight_result), ["2024-11-03"])

    def test_clips_intervals_and_rejects_bad_inputs(self):
        utc = UTC
        start = datetime(2024, 1, 1, tzinfo=utc)
        stop = datetime(2024, 1, 1, 0, 1, tzinfo=utc)
        result = session_days(
            start,
            stop,
            [
                (
                    "candidate",
                    datetime(2023, 12, 31, 23, 59, tzinfo=utc),
                    datetime(2024, 1, 1, 0, 2, tzinfo=utc),
                )
            ],
            ZoneInfo("UTC"),
        )
        self.assertEqual(result["2024-01-01"]["active_seconds"], 60.0)
        with self.assertRaises(ValueError):
            session_days(start.replace(tzinfo=None), stop, [], ZoneInfo("UTC"))
        with self.assertRaises(ValueError):
            session_days(start, stop, [("other", start, stop)], ZoneInfo("UTC"))


if __name__ == "__main__":
    unittest.main()
