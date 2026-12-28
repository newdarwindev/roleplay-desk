"""End-to-end private files and offline, test-only comparisons."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from research.ag06.__main__ import main
from research.ag06.bank import trials
from research.ag06.files import digest, read_json, save, verify
from research.ag06.tests.support import NOW, SoftwareTest, approval, observation, sheets
from research.ag06.tests.test_review import candidate_batch


class CliTest(SoftwareTest):
    def call(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            actual = main([str(a) for a in args])
        self.assertEqual(actual, code, err.getvalue() or out.getvalue())
        return out.getvalue() + err.getvalue()

    def submit(self, data):
        path = self.home / "input.json"
        save(path, data)
        self.call("freeze", "--input", path, "--out", self.home / "frozen")
        return self.home / "frozen"

    def test_empty_run_is_a_real_hold(self):
        frozen, other, run = (self.home / k for k in ("frozen", "other", "run"))
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            for path in (frozen, other):
                self.call("freeze", "--empty", "empty-edition", "--out", path)
            self.assertEqual(
                (frozen / "manifest.json").read_bytes(),
                (other / "manifest.json").read_bytes(),
            )
            self.assertEqual(read_json(frozen / "requests.json"), [])
            self.assertIn("Held", self.call("run", "--frozen", frozen, "--out", run))
            self.assertIn("verified", self.call("verify", run))
            self.assertEqual(read_json(run / "responses.json"), [])
            self.assertEqual(read_json(run / "costs.json")["requested"], 0)
            self.assertEqual(read_json(run / "metrics.json")["candidates"], {})
            self.assertIn("Comparison held", (run / "report.md").read_text())
            self.assertIn(
                "new output", self.call("run", "--frozen", frozen, "--out", run, code=2)
            )
            self.call("library", "--frozen", frozen, "--out", self.home / "empty")
            self.assertIn("No approved", (self.home / "empty/index.html").read_text())
            self.call("library", "--example", "--out", self.home / "demo")
            self.assertIn(
                "excluded from evaluation", (self.home / "demo/index.html").read_text()
            )

    def test_no_floor_no_cases_exported_and_no_approved_comparison(self):
        self.data["quality"] = None
        directory = self.submit(self.data)
        self.assertEqual(read_json(directory / "requests.json"), [])
        self.call("run", "--frozen", directory, "--out", self.home / "held")
        self.assertEqual(read_json(self.home / "held/responses.json"), [])
        self.call(
            "run",
            "--frozen",
            directory,
            "--local",
            directory / "manifest.json",
            "--out",
            self.home / "never",
            code=2,
        )
        self.assertFalse((self.home / "never").exists())

    def test_malformed_input_and_storage_fail_closed_without_input_echo(self):
        bad = self.home / "bad"
        bad.write_text("PRIVATE_DATA")
        message = self.call(
            "freeze", "--input", bad, "--out", self.home / "reject", code=2
        )
        self.assertNotIn(bad.read_text(), message)
        self.assertFalse((self.home / "reject").exists())
        with patch("research.ag06.files.shutil.disk_usage") as measured:
            measured.return_value.free = 0
            with patch("research.ag06.__main__.read_json") as read:
                self.call(
                    "freeze", "--input", bad, "--out", self.home / "blocked", code=2
                )
                read.assert_not_called()

    def test_recheck_frozen_integrity_even_with_regenerated_checksums(self):
        frozen = self.submit(self.data)
        manifest = read_json(frozen / "manifest.json")
        manifest["cases"][0]["safe"] = False
        from research.ag06.files import destination

        with destination(self.home / "tampered") as tmp:
            save(tmp / "manifest.json", manifest)
            save(tmp / "intake.json", {"manifest_sha256": digest(manifest)})
        self.call(
            "run",
            "--frozen",
            self.home / "tampered",
            "--out",
            self.home / "bad",
            code=2,
        )
        self.assertFalse((self.home / "bad").exists())

    def test_invalid_local_and_plan_rejected_atomically(self):
        frozen = self.submit(self.data)
        local = self.home / "local"
        schedule = {r["trial"]: r for r in trials(self.manifest)}
        save(local, candidate_batch(self.manifest, schedule))
        for options in [
            ["--local", local, "--local", local],
            ["--provider", local],
            ["--plan", frozen],
        ]:
            self.call(
                "run", "--frozen", frozen, "--out", self.home / "bad", *options, code=2
            )
            self.assertFalse((self.home / "bad").exists())

    def test_join_all_evaluation_tracks_and_rescore_without_mutation(self):
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            frozen = self.submit(self.data)
            schedule = {r["trial"]: r for r in trials(self.manifest)}
            batch = candidate_batch(self.manifest, schedule)
            local, signed, plans, imported, run, scored = (
                self.home / k
                for k in ("local", "signed", "plans", "imported", "run", "scored")
            )
            save(local, batch)
            payload = approval(self.manifest)
            save(signed, payload)
            with patch("research.ag06.__main__.datetime") as now:
                now.now.return_value = NOW
                self.call(
                    "plan", "--frozen", frozen, "--approval", signed, "--out", plans
                )
            plan = read_json(plans / "plan.json")
            save(
                imported,
                dict(
                    plan_sha256=digest(plan),
                    observations=[observation(plan["jobs"][0])],
                ),
            )
            self.call(
                "run",
                "--frozen",
                frozen,
                "--local",
                local,
                "--plan",
                plans,
                "--provider",
                imported,
                "--out",
                run,
            )
            metrics = read_json(run / "metrics.json")
            self.assertEqual(
                set(metrics["candidates"]),
                {"fixed", "extractive", "smollm2-135m", "gpt-6-luna"},
            )
            self.assertEqual(metrics["independent_ratings"], 0)
            self.assertEqual(read_json(run / "costs.json")["successful"], 1)
            blind = read_json(run / "blind.json")
            for i in [1, 2]:
                template = read_json(run / f"blank-review-{i}.json")
                self.assertEqual(template["packet_sha256"], digest(blind))
                self.assertEqual(len(template["ratings"]), len(blind["items"]))
                self.assertTrue(
                    all(item["accepted"] is None for item in template["ratings"])
                )
            self.call(
                "score",
                "--run",
                run,
                "--ratings",
                run / "blank-review-1.json",
                "--out",
                self.home / "empty-review",
                code=2,
            )
            paths = []
            for i, sheet in enumerate(sheets(blind)):
                path = self.home / f"sheet-{i}"
                save(path, sheet)
                paths.extend(["--ratings", path])
            self.call("score", "--run", run, *paths, "--out", scored)
            verify(run)
            report = read_json(scored / "metrics.json")
            self.assertEqual(report["independent_ratings"], len(blind["items"]) * 2)
            self.assertEqual(len(report["paired_holdout"]), 6)
            perf = report["candidates"]["smollm2-135m"]
            self.assertEqual(perf["holdout_primary"]["accepted"], 3)
            self.assertEqual(perf["all_observations"]["answered"], 5)
            self.assertEqual(
                report["candidates"]["gpt-6-luna"]["holdout_primary"]["missing"], 2
            )
            self.assertIsNone(
                report["candidates"]["gpt-6-luna"]["holdout_primary"]["at_floor"]
            )
            self.assertEqual(read_json(run / "metrics.json"), metrics)
            (run / "blind.json").write_text("{}")
            self.call(
                "score", "--run", run, *paths, "--out", self.home / "broken", code=2
            )
            self.assertFalse((self.home / "broken").exists())


if __name__ == "__main__":
    unittest.main()
