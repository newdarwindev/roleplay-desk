"""Pure arithmetic and offline simulated observations. No provider or meter I/O."""

import copy
import unittest
from collections import Counter
from decimal import Decimal

from research.ag06.budget import (
    ASTRA,
    LUNA,
    LUNA_EXTRA,
    RATES,
    REQUIRED,
    RESERVATION,
    SOL,
    base_model,
    budget_table,
    ceiling,
    estimate,
    meter_payload,
    parse_time,
    prepare,
    reconcile,
    reserve,
    usd,
)
from research.ag06.files import Invalid, digest
from research.ag06.intake import COHORTS, empty, freeze
from research.ag06.tests.support import NOW, SoftwareTest, approval, job, observation


class ArithmeticTest(unittest.TestCase):
    def test_rates_and_exact_rounded_envelope(self):
        table = budget_table()
        self.assertEqual(usd(table["base_usd"]), Decimal("0.81152"))
        self.assertEqual(usd(table["nominal_expanded_usd"]), Decimal("4.26152"))
        self.assertEqual(usd(table["hard_cap_usd"]), Decimal("6"))
        self.assertEqual(ceiling(LUNA), Decimal("0.000345"))
        self.assertEqual(estimate(ASTRA, 2200, 900), Decimal("0.0536"))
        self.assertEqual(estimate(SOL, 1600, 650), Decimal("0.0097"))
        counts = Counter(
            {(k, c): n for k, v in RATES.items() for c, n in zip(COHORTS, v[4])}
        )
        counts[LUNA, "replay"] += 10000
        for _ in range(5):
            with self.assertRaisesRegex(Invalid, "allocation"):
                reserve(counts, Decimal("4.26"))
            counts[LUNA, "replay"] -= 1
        self.assertEqual(reserve(counts, Decimal("4.26")), Decimal("4.259795"))

    def test_revised_cumulative_limit_and_luna_only_expansion(self):
        self.assertEqual(RESERVATION, Decimal("4.53"))
        self.assertEqual(budget_table()["r1_rounded_usd"], "4.26")
        self.assertEqual(budget_table()["portfolio_working_usd"], "85.00")
        counts = Counter(
            {(k, c): n for k, v in RATES.items() for c, n in zip(COHORTS, v[4])}
        )
        counts[LUNA, "replay"] += 10778
        self.assertEqual(reserve(counts, Decimal(6)), Decimal("4.529930"))
        counts[LUNA, "replay"] += 1
        with self.assertRaisesRegex(Invalid, "allocation"):
            reserve(counts, Decimal(6))

    def test_no_unplanned_premium_or_expansion(self):
        for k, rate in RATES.items():
            for c, n in zip(COHORTS, rate[4]):
                n += LUNA_EXTRA if k == LUNA else 0
                with self.subTest(model=k, cohort=c):
                    self.assertGreater(reserve(Counter({(k, c): n}), RESERVATION), 0)
                    with self.assertRaises(Invalid):
                        reserve(Counter({(k, c): n + 1}), RESERVATION)

    def test_invalid_money_model_and_expiry(self):
        for value in [
            True,
            0.5,
            "-1",
            "NaN",
            "Infinity",
            "",
            "1e2",
            "1.000000000000001",
        ]:
            with self.assertRaises(ValueError):
                usd(value)
        for name in ["unknown", LUNA + "-variant", "lun", None]:
            with self.assertRaises(ValueError):
                base_model(name)
        for time in ["2026-12-29", "tomorrowZ", "2026-12-29T12:00+04:00"]:
            with self.assertRaises(ValueError):
                parse_time(time)

    def test_empty_data_never_unlocks(self):
        manifest, _ = freeze(empty("none"))
        with self.assertRaisesRegex(Invalid, "acceptance"):
            prepare(manifest, approval(manifest), NOW)


class PlanTest(SoftwareTest):
    def prepare(self, **changes):
        return prepare(self.manifest, approval(self.manifest, **changes), NOW)

    def test_each_confirmation_is_required_and_boolean(self):
        for check in REQUIRED.split():
            for value in (False, 1, None):
                obj = approval(self.manifest)
                obj["confirmed"][check] = value
                with self.subTest(check=check), self.assertRaises(Invalid):
                    prepare(self.manifest, obj, NOW)

    def test_invalid_approvals(self):
        for changes in [
            dict(manifest_sha256="0" * 64),
            dict(available_usd="0.00034499"),
            dict(prior_usd="4.5299"),
            dict(run="a b"),
            dict(owner=None),
            dict(expired=False),
            dict(expires_at="2026-12-28T09:00:05Z"),
            dict(expires_at="2026-12-28T08:59:59Z"),
            dict(tpm=1649),
            dict(rpm=0),
            dict(elapsed_limit_s=4),
            dict(seconds_per_attempt=0),
            dict(jobs=[]),
            dict(jobs=[job(), job()]),
            dict(jobs=[job(trial="unknown")]),
            dict(jobs=[job(effort="medium")]),
            dict(jobs=[job(retries=True)]),
            dict(jobs=[job(retries=2)]),
            dict(jobs=[job("replay/repeat")]),
            dict(jobs=[job(model=ASTRA, quality_question="Test")]),
            dict(jobs=[job(), job(model=SOL)]),
            dict(jobs=[job(), job(model=SOL, effort="none")]),
        ]:
            with self.subTest(change=changes), self.assertRaises(Invalid):
                self.prepare(**changes)

    def test_authorized_local_only_never_exported(self):
        self.manifest["sources"]["fixture-replay"]["provider"] = False
        with self.assertRaisesRegex(Invalid, "rights"):
            self.prepare()

    def test_predeclared_pairs_and_no_reference_export(self):
        work = [
            job(effort="none", retries=1),
            job(model=SOL, quality_question="Test dimension", effort="medium"),
            job(model=ASTRA, quality_question="Test dimension"),
        ]
        plan = self.prepare(jobs=work)
        self.assertEqual(plan["max_attempts"], 4)
        self.assertEqual(
            usd(plan["max_usd"]), 2 * ceiling(LUNA) + ceiling(SOL) + ceiling(ASTRA)
        )
        self.assertEqual(plan["worker"], 6)
        for task in plan["jobs"]:
            self.assertEqual(
                set(task["request"]),
                {"task", "context", "question", "topic", "difficulty"},
            )
            self.assertNotIn("answer", task["request"])
        with self.assertRaisesRegex(Invalid, "allocation"):
            self.prepare(jobs=[job(retries=1)], available_usd="0.000689")

    def test_chained_subsets_share_caps_without_repeating_inference(self):
        plan = self.prepare()
        prior = dict(
            model=LUNA,
            cohort="replay",
            attempts=1,
            request_sha256=plan["jobs"][0]["request_sha256"],
        )
        with self.assertRaisesRegex(Invalid, "Repeated inference"):
            self.prepare(prior_usd="0.000345", prior_attempts=[prior])
        old = prior | {"model": ASTRA, "attempts": 2, "request_sha256": "b" * 64}
        with self.assertRaisesRegex(Invalid, "Expansion"):
            self.prepare(
                jobs=[job(), job(model=ASTRA, quality_question="Test dimension")],
                prior_usd="0.10",
                prior_attempts=[old],
            )
        with self.assertRaisesRegex(Invalid, "allocation"):
            self.prepare(prior_usd="4.5299", prior_attempts=[old])
        with self.assertRaisesRegex(Invalid, "window"):
            self.prepare(expires_at="2027-01-01T00:00:00Z")
        with self.assertRaisesRegex(Invalid, "effort"):
            self.prepare(jobs=[job(), job("replay/repeat", effort="none")])
        limited = self.prepare(tpm=9000)
        self.assertEqual(limited["jobs"][0]["minimum_interval_s"], 12)

    def test_narrow_rate_limit(self):
        with self.assertRaisesRegex(Invalid, "elapsed"):
            self.prepare(rpm=1, elapsed_limit_s=55)

    def test_model_snapshot_retained(self):
        self.assertEqual(base_model(LUNA + "-2026-12-28"), LUNA)
        plan = self.prepare(jobs=[job(model=LUNA + "-2026-12-28")])
        self.assertEqual(plan["jobs"][0]["model"], LUNA + "-2026-12-28")


class LedgerTest(SoftwareTest):
    def setUp(self):
        super().setUp()
        self.jobs = [job(), job("replay/repeat"), job("replay/paraphrase")]
        self.plan = prepare(self.manifest, approval(self.manifest, jobs=self.jobs), NOW)
        self.items = [observation(j, i * 60, cached=5) for i, j in enumerate(self.jobs)]

    def read(self, *items):
        return reconcile(
            self.plan, {"plan_sha256": digest(self.plan), "observations": list(items)}
        )

    def test_no_private_fields_may_reach_meter(self):
        item = self.items[0]
        result = meter_payload("test-only", LUNA, item["receipt"], item["tokens"])
        self.assertEqual(
            set(result), set("worker run receipt model input cached output".split())
        )
        self.assertEqual(result["worker"], 6)
        self.assertEqual(result["input"], 36)
        self.assertEqual(result["output"], 14)
        self.assertEqual(result["cached"], 5)
        for changes in [
            dict(input=True),
            dict(cached=37),
            dict(input=1201),
            dict(output=451),
            dict(raw="x"),
        ]:
            with self.assertRaises(Invalid):
                meter_payload(
                    "test-only", LUNA, item["receipt"], item["tokens"] | changes
                )
        with self.assertRaises(Invalid):
            meter_payload("test-only", LUNA, "raw-id", item["tokens"])

    def test_cached_cost_separate_from_settled_and_partial_coverage(self):
        rows = [x | {"settled_usd": "0.00001"} for x in self.items]
        account, observed = self.read(*rows)
        self.assertEqual(account["stop"], "complete")
        self.assertEqual(account["repeated"], 2)
        self.assertEqual(account["unique_cases"], 1)
        self.assertEqual(account["successful"], 3)
        self.assertEqual(account["input"], 108)
        self.assertEqual(account["cached"], 15)
        self.assertEqual(account["output"], 42)
        self.assertEqual(account["settled_usd"], "0.00003")
        self.assertEqual(account["langfuse_usd"], "0.0000318")
        self.assertEqual(observed[0]["latency_ms"], 1000)
        partial, _ = self.read(rows[0], self.items[1])
        self.assertEqual(partial["stop"], "partial")
        self.assertEqual(partial["missing"], 1)
        self.assertIsNone(partial["settled_usd"])

    def test_errors_stop_and_retain_exposure(self):
        for status in ("timeout", "rate-limit", "failed"):
            failed = {
                k: self.items[0][k]
                for k in ("trial", "model", "started_at", "ended_at")
            }
            failed["status"] = status
            account, responses = self.read(failed)
            self.assertEqual(account["failed"], 1)
            self.assertEqual(account["stop"], status)
            self.assertEqual(usd(account["outstanding_usd"]), ceiling(LUNA))
            self.assertIsNone(responses[0]["text"])
            with self.assertRaisesRegex(Invalid, "continued"):
                self.read(failed, self.items[1])

    def test_synthetic_missing_or_inconsistent_meter_readback_rejected(self):
        item = self.items[0]
        for change in [
            dict(synthetic=True),
            dict(environment="aniagents-synthetic"),
            dict(trace="0" * 32),
            dict(observation="f" * 16),
            dict(session="other"),
            dict(usage=dict(input=36, output=14)),
            dict(langfuse_usd=0),
            dict(langfuse_usd=0.1),
            dict(private="discard"),
        ]:
            with self.subTest(change=change), self.assertRaises(Invalid):
                self.read(item | {"meter": item["meter"] | change})
        for change in [
            dict(trial="wrong"),
            dict(model=SOL),
            dict(receipt="raw"),
            dict(status="unverified"),
            dict(text=None),
            dict(text="bad@example.invalid"),
            dict(settled_usd="0.01"),
            dict(ended_at="2026-12-28T13:00:00Z"),
        ]:
            with self.assertRaises(Invalid):
                self.read(item | change)
        with self.assertRaisesRegex(Invalid, "Duplicate"):
            self.read(item, self.items[1] | {"receipt": item["receipt"]})

    def test_order_bound_to_plan_and_deadline(self):
        item = self.items[0]
        with self.assertRaises(Invalid):
            self.read(self.items[1])
        with self.assertRaises(Invalid):
            self.read(item, observation(self.jobs[1], 2))
        with self.assertRaises(Invalid):
            reconcile(self.plan, {"plan_sha256": "unknown", "observations": []})
        with self.assertRaises(Invalid):
            self.read(*self.items, self.items[0])
        before = copy.deepcopy(self.plan)
        first = self.read(*self.items)
        self.assertEqual(self.read(*self.items), first)
        self.assertEqual(self.plan, before)
