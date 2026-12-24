"""The two hosts consume the same edit plan using different offset units."""

import random
import unittest

from scripts.questions import BANK
from src import controls, steps


def run(before, after, **options):
    plan = list(steps.changes(before, after, **options))
    frames = []
    for index, (at, take, text, kind) in enumerate(plan):
        if options.get("utf16"):
            prev = before.encode("utf-16-le")
            assert 0 <= 2 * at <= 2 * (at + take) <= len(prev)
            before = (
                prev[: 2 * at] + text.encode("utf-16-le") + prev[2 * (at + take) :]
            ).decode("utf-16-le")
        else:
            assert 0 <= at <= at + take <= len(before)
            before = before[:at] + text + before[at + take :]
        if kind == "typo":
            assert plan[index + 1][-1] == "repair"
        frames.append(before)
    assert before == after, (before, after)
    return frames


class StepTest(unittest.TestCase):
    def test_every_shipped_program(self):
        programs = [
            row["detail"].split("\n", 1)[1][:-3]
            for row in BANK
            if row["detail"].startswith("```python")
        ]
        self.assertEqual(set(programs), controls.presets())
        self.assertEqual(len(programs), 20)
        for first, second in zip(programs, programs[1:] + [programs[0]]):
            self.assertEqual(run("", first), run("", first, utf16=True))
            self.assertEqual(run(first, second), run(first, second, utf16=True))

    def test_short_press_and_repair(self):
        result = run("", "fast small model")
        self.assertEqual(
            result, ["fast", "fast small", "fast small moedl", "fast small model"]
        )
        self.assertEqual(run("abc = 3", "abc = 4"), ["abc = 4"])
        self.assertEqual(run("exact", "exact"), [])
        self.assertEqual(
            run("", "  alpha \n\tbeta gamma  ", slips=False),
            [
                "  alpha",
                "  alpha \n\tbeta",
                "  alpha \n\tbeta gamma",
                "  alpha \n\tbeta gamma  ",
            ],
        )

    def test_linked_practice_and_clean_mode(self):
        first = "result = old_fields <= new_fields\n"
        second = "result = len(old_fields - new_fields)\n"
        self.assertIn("typo", [row[3] for row in steps.changes("", first)])
        for source, target in [("", first), (first, second)]:
            self.assertEqual(run(source, target), run(source, target, utf16=True))
            self.assertFalse(
                any(
                    kind in {"typo", "repair"}
                    for *_, kind in steps.changes(source, target, slips=False)
                )
            )

    def test_interior_insertions_and_deletions(self):
        rng = random.Random(3)
        alphabet = "  abλΔ(){}[]0123🧪\n\r\t=😀例,."
        for _ in range(110):
            old, new = (
                "".join(rng.choices(alphabet, k=rng.randrange(1, 50))) for _ in range(2)
            )
            if new.strip():
                self.assertEqual(run(old, new), run(old, new, utf16=True))
        run("a" * 8000, "Z")
        run("a", "_" * 8000)

    def test_reject_invalid_inputs(self):
        for a, b in [
            ("", "\t"),
            ("", ""),
            (None, "hint"),
            ("x", "X\0"),
            ("x" * 8001, "x"),
            ("x", "x" * 8001),
        ]:
            with self.assertRaises(ValueError):
                list(steps.changes(a, b))
