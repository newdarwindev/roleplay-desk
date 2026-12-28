"""Exclusions, separation, scope boundaries and immutable evidence."""

import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.ag06.bank import example_cards
from research.ag06.files import (
    ROOT,
    Invalid,
    destination,
    digest,
    read_json,
    save,
    storage,
    verify,
)
from research.ag06.intake import empty, freeze, inventory
from research.ag06.tests.support import SoftwareTest, packet


class InventoryTest(unittest.TestCase):
    def test_no_qualified_inputs_is_a_valid_receipt(self):
        manifest, receipt = freeze(empty("edition-one"))
        self.assertEqual(receipt["accepted_unique"], 0)
        self.assertEqual(receipt["submitted"], 0)
        self.assertEqual(receipt["rejected"], 0)
        self.assertEqual(receipt["unknown"], 0)
        self.assertEqual(
            receipt["splits"], {"library": [], "validation": [], "holdout": []}
        )
        self.assertEqual([item["turns"] for item in inventory()[0]], [100, 12])
        self.assertEqual(receipt["unknown_inventory_turns"], 112)
        self.assertEqual(receipt["manifest_sha256"], digest(manifest))
        self.assertNotEqual(manifest, freeze(empty("edition-two"))[0])

    def test_test_origin_never_qualifies(self):
        manifest, receipt = freeze(packet())
        self.assertFalse(manifest["cases"])
        self.assertFalse(manifest["sources"])
        self.assertEqual(receipt["unknown"], 4)

    def test_strict_json_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.json"
            for content in (
                b'{"x":1,"x":2}',
                b'{"y":1e500}',
                b"NaN",
                b"Infinity",
                b'"\\udcff"',
                b"{",
                b"\xff",
            ):
                path.write_bytes(content)
                with self.assertRaises(Invalid):
                    read_json(path)
            with self.assertRaises(Invalid):
                read_json(path, limit=0)
            link = path.with_name("link")
            link.symlink_to(path)
            with self.assertRaises(Invalid):
                read_json(link)

    def test_low_space_before_intake_and_after_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output"
            with patch("research.ag06.files.shutil.disk_usage") as measured:
                measured.return_value.free = 0
                with self.assertRaisesRegex(Invalid, "before intake"):
                    with destination(target):
                        self.fail("read despite low space")
                measured.return_value.free = 10**12
                with self.assertRaisesRegex(Invalid, "reserve"):
                    with destination(target):
                        measured.return_value.free = 0
                self.assertFalse(target.exists())
                self.assertFalse(list(Path(tmp).iterdir()))

    def test_contingency_and_input_size_scale(self):
        before = storage(Path.cwd())
        self.assertGreaterEqual(before["reserve_bytes"] * 4, before["projected_bytes"])
        with patch("research.ag06.files.shutil.disk_usage") as measured:
            measured.return_value.free = 10**12
            self.assertGreater(
                storage(Path.cwd(), 10**9)["projected_bytes"], before["projected_bytes"]
            )

    def test_private_write_once_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output"
            with destination(target) as stage:
                save(stage / "record", {"test": True})
            verify(target)
            for item in [target, *target.iterdir()]:
                self.assertEqual(item.stat().st_mode & 0o077, 0)
            with self.assertRaises(Invalid):
                with destination(target):
                    self.fail("overwrote receipt")
            extra = target / "other"
            extra.touch()
            with self.assertRaisesRegex(Invalid, "inventory"):
                verify(target)
            extra.unlink()
            (target / "record").write_text("changed")
            with self.assertRaisesRegex(Invalid, "checksum"):
                verify(target)

    def test_no_checkout_or_redirected_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "alias"
            os.symlink(ROOT, link)
            for path in (
                ROOT / "unexpected",
                link / "unexpected",
                ROOT / "research/ag06/unexpected",
            ):
                with self.assertRaisesRegex(Invalid, "checkout"):
                    with destination(path):
                        self.fail("wrote to checkout")


class IntakeTest(SoftwareTest):
    def test_frozen_count_repeat_and_digest(self):
        self.assertEqual(self.intake["planned_repeat_observations"], 2)
        self.assertEqual(self.intake["library"], 1)
        self.assertEqual(self.intake["missing_cohorts"], [])
        self.assertEqual(freeze(self.data), (self.manifest, self.intake))
        self.data["cases"][1]["revision"] = "r2"
        self.assertNotEqual(
            freeze(self.data)[1]["manifest_sha256"], self.intake["manifest_sha256"]
        )

    def test_unknown_is_neither_rejected_nor_eligible(self):
        self.data["cases"].extend([None, {"reviewer": "not-an-approval"}])
        for case, status in zip(
            self.data["cases"], ["changed", "scrapped", "rejected", "pending"]
        ):
            case["decision"] = status
        m, r = freeze(self.data)
        self.assertEqual((r["rejected"], r["unknown"], len(m["cases"])), (3, 3, 0))
        self.assertEqual(
            [i["reasons"][0] for i in r["exclusions"][:3]],
            ["changed", "scrapped", "rejected"],
        )
        self.assertNotIn(self.data["cases"][0]["answer"], str(r))

    def test_missing_provenance_and_unapproved_fields(self):
        for field, value in (
            ("source", "missing"),
            ("reviewer", ""),
            ("reference_source", "missing"),
            ("revision", ""),
            ("safe", 1),
            ("fictional", False),
            ("language", "de"),
            ("reference_complete", 1),
            ("owner", "pending"),
            ("rubric", []),
            ("split", "train"),
            ("cohort", "library"),
            ("id", "bad space"),
            ("paraphrase", self.data["cases"][-1]["question"]),
            ("raw", "not-in-schema"),
            ("answer", " "),
            ("question", "a" * 801),
            ("context", "ssh host"),
            ("answer", "email@example.invalid"),
            ("topic", "https://example.invalid"),
            ("answer", "a\nb"),
            ("answer", "a<>"),
        ):
            data = copy.deepcopy(self.data)
            data["cases"][-1][field] = value
            with self.subTest(field=field, value=value):
                m, r = freeze(data)
                self.assertEqual(r["unknown"], 1)
                self.assertFalse(any(row["cohort"] == "replay" for row in m["cases"]))

    def test_safe_source_review_required_for_both_sources(self):
        for key, value in (
            ("origin", "model"),
            ("local", False),
            ("rights", ""),
            ("rights", "unverified"),
            ("approved_by", "pending"),
            ("provider", 1),
            ("approved_by", ""),
            ("independent", False),
            ("revision", None),
        ):
            data = copy.deepcopy(self.data)
            data["sources"]["other"] = data["sources"]["fixture-replay"].copy()
            data["sources"]["other"][key] = value
            data["cases"][-1]["reference_source"] = "other"
            self.assertEqual(freeze(data)[1]["unknown"], 1)

    def test_bundled_starter_cannot_be_relabelled(self):
        row = self.data["cases"][0]
        row["question"] = next(example_cards())["question"]
        self.assertIn(
            "packaged-fixture", freeze(self.data)[1]["exclusions"][0]["reasons"]
        )

    def test_gold_leakage(self):
        for key in ("question", "answer"):
            data = copy.deepcopy(self.data)
            data["cases"][1]["context"] = data["cases"][1][key]
            r = freeze(data)[1]
            self.assertIn("reference-leakage", r["exclusions"][0]["reasons"])

    def test_two_sided_quarantine(self):
        for k in (
            "family",
            "scenario",
            "source",
            "reference_source",
            "reference_id",
            "id",
            "answer",
            "question",
        ):
            data = copy.deepcopy(self.data)
            data["cases"][1][k] = data["cases"][0][k]
            with self.subTest(group=k):
                m, r = freeze(data)
                self.assertEqual(r["rejected"], 2)
                self.assertEqual(len(m["cases"]), 2)

    def test_reordered_mirror_and_near_duplicates(self):
        data = self.data
        a, b = data["cases"][:2]
        b["question"] = a["question"].upper().replace(" ", "   ")
        self.assertEqual(freeze(data)[1]["rejected"], 2)
        b["question"] = a["question"] + " Now?"
        self.assertIn("near-duplicate", freeze(data)[1]["exclusions"][0]["reasons"])
        self.assertEqual(freeze(data)[1]["rejected"], 2)
        self.assertEqual(
            freeze(data | {"cases": list(reversed(data["cases"]))})[0]["cases"],
            freeze(data)[0]["cases"],
        )

    def test_corpus_metadata_and_family_overlap(self):
        self.data["corpus"] = [
            dict(
                source="other",
                rights="test",
                revision="one",
                families=["replay"],
                rows=1,
            )
        ]
        m, r = freeze(self.data)
        self.assertEqual(r["separate_corpus_sources"], 1)
        self.assertNotIn("replay", r["splits"]["holdout"])
        m["corpus_index"][0]["training_text"] = "forbidden"
        with self.assertRaises(Invalid):
            freeze(self.data)

    def test_invalid_plan_or_expected_count(self):
        for delta in (
            {"reviewers": ["a", "a"]},
            {"floor": True},
            {"floor": 0},
            {"candidates": {"unknown": "1"}},
            {"minimum_holdout": 0},
            {"margin": 5},
        ):
            with self.subTest(change=delta), self.assertRaises(Invalid):
                freeze(self.data | {"quality": self.data["quality"] | delta})
        self.data["expected"]["question_bank"] = 0
        with self.assertRaises(Invalid):
            freeze(self.data)
