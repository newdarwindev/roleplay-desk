"""Durability and restart behavior using local test data, without a real meter."""

from datetime import timedelta
from unittest.mock import patch

from research.ag06.budget import LUNA, prepare, reconcile
from research.ag06.collection import Collection
from research.ag06.files import Invalid
from research.ag06.tests.support import NOW, SoftwareTest, approval, job, observation


class CollectionTest(SoftwareTest):
    def setUp(self):
        super().setUp()
        self.approval = approval(self.manifest, jobs=[job(), job("replay/repeat")])
        self.plan = prepare(self.manifest, self.approval, NOW)
        self.collection = self.reopen()
        time = patch("research.ag06.collection.now", return_value=NOW)
        self.clock = time.start()
        self.addCleanup(time.stop)

    def reopen(self):
        return Collection(self.home, self.manifest, self.approval, self.plan)

    def success(self, seconds=0):
        self.clock.return_value = NOW + timedelta(seconds=seconds)
        release = self.collection.claim()
        item = observation(release["job"], seconds)
        self.clock.return_value += timedelta(seconds=1)
        self.collection.record(
            release["ordinal"],
            item["model"],
            item["status"],
            text=item["text"],
            tokens=item["tokens"],
            receipt=item["receipt"],
        )
        return item

    def test_restart_preserves_only_identical_pending_submission(self):
        item = self.success()
        pending = self.collection.pending()
        self.assertEqual(
            set(pending), set("worker run receipt model input output cached".split())
        )
        self.assertNotIn(item["text"], str(pending))
        other = self.reopen()
        self.assertEqual(other.pending(), pending)
        with self.assertRaisesRegex(Invalid, "reconcile"):
            other.claim()
        with self.assertRaisesRegex(Invalid, "exposure"):
            other.export()
        with self.assertRaisesRegex(Invalid, "observation"):
            other.acknowledge(item["meter"] | {"synthetic": True})
        self.assertEqual(other.pending(), pending)
        other.acknowledge(item["meter"])
        self.assertIsNone(self.collection.pending())
        with self.assertRaisesRegex(Invalid, "capacity"):
            self.collection.claim()
        next_item = self.success(30)
        self.collection.acknowledge(next_item["meter"])
        with self.assertRaisesRegex(Invalid, "No further"):
            self.reopen().claim()
        batch = self.reopen().export()
        account, predictions = reconcile(self.plan, batch)
        self.assertEqual(account["successful"], 2)
        self.assertEqual(account["unique_cases"], 1)
        self.assertEqual(predictions[1]["text"], item["text"])

    def test_claim_cannot_repeat_even_after_process_loss(self):
        claimed = self.collection.claim()
        self.assertGreater(claimed["free_bytes"], 0)
        self.assertGreater(claimed["allocated_bytes"], 0)
        with self.assertRaises(Invalid):
            self.reopen().claim()
        with self.assertRaises(Invalid):
            self.reopen().record(1, LUNA, "failed")
        with self.assertRaises(Invalid):
            self.reopen().record(0, LUNA, "answered", text="private@example.invalid")
        self.assertIsNone(self.collection.pending())
        with self.assertRaises(Invalid):
            self.reopen().acknowledge({})

    def test_unsafe_content_is_dropped_before_meter_and_stops(self):
        release = self.collection.claim()
        item = observation(release["job"])
        sentinel = "do-not-save@example.invalid"
        self.collection.record(
            0,
            LUNA,
            "answered",
            text=sentinel,
            receipt=item["receipt"],
            tokens=item["tokens"],
        )
        self.assertNotIn(sentinel.encode(), self.collection.path.read_bytes())
        self.assertEqual(self.collection.pending()["receipt"], item["receipt"])
        self.collection.acknowledge(item["meter"])
        with self.assertRaisesRegex(Invalid, "reconcile"):
            self.collection.claim()
        ledger, answers = reconcile(self.plan, self.collection.export())
        self.assertIsNone(answers[0]["text"])
        self.assertEqual(ledger["successful"], 1)
        self.assertEqual(ledger["stop"], "withheld")
        self.assertEqual(ledger["withheld"], 1)

    def test_failed_request_terminates_collection(self):
        self.collection.claim()
        self.collection.record(0, LUNA, "rate-limit")
        with self.assertRaisesRegex(Invalid, "reconcile"):
            self.reopen().claim()
        result, _ = reconcile(self.plan, self.collection.export())
        self.assertEqual(result["stop"], "rate-limit")
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["outstanding_usd"], "0.000345")

    def test_duplicate_receipt_keeps_second_claim_open(self):
        item = self.success()
        self.collection.acknowledge(item["meter"])
        self.clock.return_value += timedelta(minutes=1)
        self.collection.claim()
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.collection.record(
                1,
                LUNA,
                "answered",
                text=item["text"],
                receipt=item["receipt"],
                tokens=item["tokens"],
            )
        with self.assertRaises(Invalid):
            self.collection.export()

    def test_capacity_and_expiry_checked_before_each_release(self):
        with patch("research.ag06.collection.shutil.disk_usage") as disk:
            disk.return_value.free = 1
            with self.assertRaisesRegex(Invalid, "capacity"):
                self.collection.claim()
        self.clock.return_value += timedelta(days=1)
        with self.assertRaisesRegex(Invalid, "time boundary"):
            self.collection.claim()
        self.assertFalse(self.collection.export()["observations"])

    def next_run(self, **fields):
        signed = approval(
            self.manifest, run="next-test", jobs=[job("question-bank/first")], **fields
        )
        plan = prepare(self.manifest, signed, NOW)
        return Collection(self.home, self.manifest, signed, plan)

    def test_new_batch_cannot_drop_prior_exposure_or_reclaim_stale_job(self):
        with self.assertRaisesRegex(Invalid, "prior reservation"):
            self.next_run()
        carried = self.collection.commitments()
        self.assertEqual(carried["prior_usd"], "0.000690")
        self.assertEqual(len(carried["prior_attempts"]), 2)
        with self.assertRaisesRegex(Invalid, "prior attempts"):
            self.next_run(
                **(carried | {"prior_attempts": carried["prior_attempts"][:1]})
            )
        item = self.success()
        with self.assertRaisesRegex(Invalid, "unresolved"):
            self.next_run(**carried)
        self.collection.acknowledge(item["meter"])
        new = self.next_run(**carried)
        with self.assertRaisesRegex(Invalid, "superseded"):
            self.collection.claim()
        with self.assertRaisesRegex(Invalid, "capacity"):
            new.claim()
        self.clock.return_value += timedelta(minutes=1)
        self.assertEqual(new.claim()["ordinal"], 0)
        self.assertEqual(len(self.collection.export()["observations"]), 1)
        self.assertEqual(new.commitments()["prior_usd"], "0.001035")

    def test_changed_run_metadata_and_permissions_fail(self):
        self.collection.plan["jobs"][0]["effort"] = "none"
        with self.assertRaisesRegex(Invalid, "changed"):
            self.collection.claim()
        with self.assertRaises(Invalid):
            Collection(self.home, self.manifest, self.approval, self.collection.plan)
        self.approval["owner"] = "other"
        self.plan = prepare(self.manifest, self.approval, NOW)
        with self.assertRaisesRegex(Invalid, "already identifies"):
            self.reopen()
        self.home.chmod(0o755)
        with self.assertRaisesRegex(Invalid, "private"):
            self.reopen()
