"""Blind scoring, primary case denominators and predeclared acceptance."""

import copy
import unittest

from research.ag06.bank import LocalBank, library_html, trials
from research.ag06.evaluation import import_local, local_responses
from research.ag06.files import Invalid, digest
from research.ag06.review import blind, ratings_for, score, target
from research.ag06.statistics import kappa, mcnemar, paired, percentile, wilson
from research.ag06.tests.support import SoftwareTest, sheets


class StatisticTest(unittest.TestCase):
    def test_percentile_wilson(self):
        self.assertIsNone(percentile([], 0.5))
        self.assertEqual(percentile([2, 1, 3, 4], 0.5), 2)
        self.assertEqual(percentile(range(1, 101), 0.95), 95)
        self.assertIsNone(wilson(0, 0))
        self.assertAlmostEqual(wilson(0, 10)[1], 0.2775328, places=6)
        self.assertAlmostEqual(wilson(5, 10)[0], 0.236593, places=6)

    def test_independent_agreement_and_exact_test(self):
        self.assertIsNone(kappa([]))
        self.assertIsNone(kappa([(True, True)]))
        self.assertEqual(kappa([(True, False), (False, True)]), -1)
        self.assertEqual(kappa([(True, True), (False, False)]), 1)
        self.assertIsNone(mcnemar(0, 0))
        self.assertEqual(mcnemar(0, 5), 0.0625)
        self.assertEqual(mcnemar(2, 2), 1.0)
        self.assertEqual(mcnemar(2, 4), 0.6875)

    def test_paired_cluster_bootstrap(self):
        self.assertIsNone(paired([], 0))
        small = paired([("x", 1, 1), ("x", -1, 0)], 0)
        self.assertIsNone(small["family_bootstrap_95"])
        self.assertIsNone(small["mcnemar_exact_p"])
        rows = [("x", 1, 0.1), ("y", 1, 0.1)]
        result = paired(rows, 0.05)
        self.assertEqual(result, paired(rows, 0.05))
        self.assertEqual(result["family_bootstrap_95"], [1.0, 1.0])
        self.assertEqual(result["cost_family_bootstrap_95"], [0.1, 0.1])
        self.assertTrue(result["within_margin"])


class BankTest(SoftwareTest):
    def test_cases_stay_in_their_own_split(self):
        cards = library_html(self.manifest)
        self.assertIn(self.data["cases"][0]["question"], cards)
        for r in self.data["cases"][1:]:
            self.assertNotIn(r["question"], cards)
            self.assertNotIn(r["answer"], cards)
        self.assertNotIn("<script", cards)
        self.assertNotIn("http", cards.replace("http-equiv", ""))
        self.assertIn("default-src 'none'", cards)
        self.assertEqual(library_html().count("<article "), 12)

    def test_fixed_replay_swap_and_no_gold(self):
        schedule = list(trials(self.manifest))
        self.assertEqual(len(schedule), 5)
        requests = [t for t in schedule if t["cohort"] == "replay"]
        first, second, variant = requests
        self.assertEqual(first["request"], second["request"])
        self.assertEqual(first["reader"], second["candidate"])
        self.assertNotEqual(
            first["request"]["question"], variant["request"]["question"]
        )
        self.assertEqual(len({r["trial"] for r in requests}), 3)
        for t in schedule:
            self.assertNotIn("reference", t["request"])
            self.assertNotIn("answer", t["request"])
            if t["cohort"] == "question_bank":
                self.assertNotIn("question", t["request"])

    def test_lookup_abstention_and_context_rule(self):
        bank = LocalBank(self.manifest["cases"])
        row = self.data["cases"][0]
        request = {k: row[k] for k in ("context", "question", "topic", "difficulty")}
        request["task"] = "answer"
        self.assertEqual(bank.fixed(request), row["answer"])
        self.assertIsNone(bank.fixed(request | {"context": "different"}))
        self.assertIsNone(bank.fixed(request | {"difficulty": "different"}))
        self.assertIsNone(bank.fixed(request | {"question": "different"}))
        self.assertIsNone(bank.extractive(request | {"question": "unrelated"}))
        test = request | {"question": "museum", "context": "Museum. Another museum."}
        self.assertEqual(bank.extractive(test), "Museum.")
        self.assertIsNone(bank.extractive(test | {"context": "Museum. Museum."}))
        duplicate = LocalBank([row, row])
        self.assertIsNone(duplicate.fixed(request | {"task": "question"}))
        self.assertIsNone(duplicate.extractive(request | {"task": "question"}))

    def test_no_test_reference_access_by_local_methods(self):
        schedule = {t["trial"]: t for t in trials(self.manifest)}
        original = [r["text"] for r in local_responses(self.manifest, schedule)]
        for row in self.manifest["cases"]:
            if row["split"] != "library":
                row["answer"] = "never show this"
        self.assertEqual(
            original, [r["text"] for r in local_responses(self.manifest, schedule)]
        )


def candidate_batch(manifest, schedule):
    cases = {r["id"]: r for r in manifest["cases"]}
    return dict(
        usage="evaluation-only",
        model="smollm2-135m",
        revision="test-weights",
        hardware=None,
        manifest_sha256=digest(manifest),
        observations=[
            dict(
                trial=k,
                request_sha256=digest(t["request"]),
                latency_ms=10,
                status="answered",
                text=target(cases[t["case"]]),
            )
            for k, t in schedule.items()
        ],
    )


class ReviewTest(SoftwareTest):
    def setUp(self):
        super().setUp()
        self.schedule = {t["trial"]: t for t in trials(self.manifest)}
        self.batch = candidate_batch(self.manifest, self.schedule)
        self.rows = list(import_local(self.manifest, self.schedule, self.batch))
        self.packet = blind(self.manifest, self.schedule, self.rows)
        self.sheets = sheets(self.packet)

    def metrics(self, reviews):
        return score(self.manifest, self.schedule, self.rows, self.packet, reviews)[
            "candidates"
        ]["smollm2-135m"]

    def test_blinding_and_exact_agreement_not_quality(self):
        self.assertEqual(len(self.packet["items"]), 5)
        for row in self.packet["items"]:
            self.assertFalse(
                {"candidate", "latency_ms", "effort", "model", "trial"} & row.keys()
            )
        stats = self.metrics([])
        self.assertEqual(stats["all_observations"]["exact_fidelity"], 1)
        self.assertIsNone(stats["holdout_primary"]["acceptance"])
        self.assertIsNone(stats["holdout_primary"]["at_floor"])
        self.assertEqual(stats["holdout_primary"]["pending_reviews"], 3)
        self.assertIsNone(self.metrics(self.sheets[:1])["holdout_primary"]["at_floor"])

    def test_two_reviewers_and_primary_denominators(self):
        result = self.metrics(self.sheets)
        h = result["holdout_primary"]
        self.assertEqual(h["eligible"], 3)
        self.assertEqual(h["families"], 3)
        self.assertEqual(h["accepted"], 3)
        self.assertEqual(h["acceptance"], 1)
        self.assertTrue(h["at_floor"])
        self.assertFalse(h["lower_bound_at_floor"])
        self.assertEqual(result["all_observations"]["eligible"], 5)
        self.assertEqual(result["all_observations"]["correction_minutes"], 5)
        self.assertEqual(result["cohorts"]["replay"]["eligible"], 3)
        for variant in ("repeat", "paraphrase"):
            self.assertEqual(result["replay"][variant]["accepted_pairs"], 1)
            self.assertEqual(result["replay"][variant]["human_equivalence"], 1)
            self.assertEqual(result["replay"][variant]["normalized_if_accepted"], 1)

    def test_one_independent_reviewer_no_kappa(self):
        self.manifest["quality"]["reviewers"] = ["test-one"]
        h = self.metrics(self.sheets[:1])["holdout_primary"]
        self.assertEqual(h["reviewed"], 3)
        self.assertIsNone(h["kappa"])
        self.assertIsNone(h["disagreements"])

    def test_disagreement_is_conservative(self):
        for vote in self.sheets[0]["ratings"]:
            vote.update(accepted=False, errors=["test"])
        summary = self.metrics(self.sheets)["holdout_primary"]
        self.assertFalse(summary["at_floor"])
        self.assertEqual(summary["acceptance"], 0)
        self.assertEqual(summary["errors"], {"test": 3})
        self.assertEqual(summary["disagreements"], 3)
        self.assertEqual(summary["kappa"], 0)

    def test_invalid_review_never_scores(self):
        bad = self.sheets[0]
        for change in (
            dict(reviewer="unknown"),
            dict(packet_sha256="wrong"),
            dict(ratings=bad["ratings"] * 2),
        ):
            with self.assertRaises(Invalid):
                self.metrics([bad | change])
        for delta in (
            dict(axes={}),
            dict(accepted=1),
            dict(blind_id="unknown"),
            dict(accepted=False),
            dict(minutes=-1),
            dict(errors=["a", "a"]),
        ):
            with self.assertRaises(Invalid):
                self.metrics([bad | {"ratings": [bad["ratings"][0] | delta]}])
        with self.assertRaises(Invalid):
            ratings_for(None, self.packet, [])

    def test_unknown_missing_failed_and_abstention(self):
        self.rows.pop(0)
        self.rows[0].update(status="failed", text=None)
        self.rows[1].update(status="abstained", text=None)
        result = self.metrics([])["all_observations"]
        self.assertEqual(
            (result["missing"], result["failed"], result["abstained"]), (1, 1, 1)
        )
        self.assertIsNone(result["acceptance"])
        self.assertIsNone(result["metered_usd_per_accept"])

    def test_revision_or_request_drift_is_rejected(self):
        for change in (
            dict(usage="train"),
            dict(revision="unapproved"),
            dict(model="another"),
            dict(observations=[]),
            dict(observations=self.batch["observations"] * 2),
        ):
            with self.assertRaises(Invalid):
                list(import_local(self.manifest, self.schedule, self.batch | change))
        for change in (
            dict(request_sha256="wrong"),
            dict(status="timeout"),
            dict(text=None),
            dict(latency_ms=-10),
            dict(status="abstained"),
            dict(trial="unknown"),
        ):
            batch = copy.deepcopy(self.batch)
            batch["observations"][0].update(change)
            with self.assertRaises(Invalid):
                list(import_local(self.manifest, self.schedule, batch))
