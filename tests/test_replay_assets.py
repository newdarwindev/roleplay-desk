"""Exercise the release and Pages checks with synthetic media and a fake Actions run."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import replay_assets as replay

SHA = "a" * 40
RUN_ID = 1234


class ReplayPublicationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "capture"
        self.source.mkdir()
        self.package = self.root / "recordings"
        self.site = self.root / "site"
        for name in replay.MEDIA:
            header = b"\0\0\0\x18ftyp" if name.endswith("mp4") else b"\xff\xd8\xff"
            (self.source / name).write_bytes(header + name.encode())
        environment = patch.dict(
            os.environ,
            RUNNER_NAME=replay.RUNNER,
            GITHUB_REF="refs/heads/main",
            GITHUB_SHA=SHA,
            GITHUB_RUN_ID=str(RUN_ID),
        )
        environment.start()
        self.addCleanup(environment.stop)
        replay.package(self.source, self.package)
        self.ci_run = {
            "path": ".github/workflows/strix.yml",
            "head_sha": SHA,
            "head_branch": "main",
            "event": "push",
            "conclusion": "success",
            "run_attempt": 2,
        }
        self.job = {
            "name": "test",
            "runner_name": replay.RUNNER,
            "labels": ["self-hosted", "linux", "x64", "strix"],
            "conclusion": "success",
        }
        self.asset = {"name": f"test-recordings-{SHA}-2", "id": 42, "expired": False}
        self.release = {"draft": False, "prerelease": False, "assets": []}
        self.main = {"sha": SHA}
        self.zip()
        api = patch.object(replay, "api", side_effect=self.api)
        api.start()
        self.addCleanup(api.stop)

    def zip(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for file in self.package.iterdir():
                archive.write(file, file.name)
        self.raw = buffer.getvalue()
        self.asset["digest"] = "sha256:" + replay.sha(self.raw)
        self.release["assets"] = [
            {"name": replay.ARCHIVE, "digest": self.asset["digest"]}
        ]

    def api(self, route):
        if route == "actions/artifacts/42/zip":
            return self.raw
        version = (replay.ROOT / "VERSION").read_text().strip()
        data = {
            "actions/runs/1234": self.ci_run,
            "actions/runs/1234/attempts/2/jobs": {"jobs": [self.job]},
            f"actions/runs/1234/artifacts?name=test-recordings-{SHA}-2": {
                "artifacts": [self.asset]
            },
            f"releases/tags/v{version}": self.release,
            "commits/main": self.main,
            f"commits/v{version}": {"sha": SHA},
        }
        return json.dumps(data[route]).encode()

    def test_site_and_release_downloads_are_identical_to_the_strix_artifact(self):
        destination = self.root / "release"
        with redirect_stdout(io.StringIO()):
            replay.publish(destination, SHA, RUN_ID)
            replay.publish(self.site, SHA, RUN_ID, site=True)
        self.assertEqual(
            {p.name for p in self.site.iterdir()}, {*replay.SITE, "replays"}
        )
        clips = self.site / "replays"
        for directory in (destination, clips):
            self.assertEqual((directory / replay.ARCHIVE).read_bytes(), self.raw)
            self.assertEqual(
                (directory / "test-recordings.zip.sha256").read_text(),
                f"{replay.sha(self.raw)}  test-recordings.zip\n",
            )
        manifest = json.loads((clips / "manifest.json").read_text())
        self.assertEqual(manifest["commit"], SHA)
        self.assertEqual(manifest["archive_sha256"], replay.sha(self.raw))
        self.assertTrue(
            manifest["artifact_url"].endswith("/actions/runs/1234/artifacts/42")
        )
        for name in replay.MEDIA:
            self.assertEqual(
                (clips / name).read_bytes(), (self.source / name).read_bytes()
            )
            self.assertEqual(
                manifest["sha256"][name], replay.sha((clips / name).read_bytes())
            )

    def test_rejects_other_workflows_revisions_runners_or_failed_checks(self):
        for target, key, value in [
            (self.ci_run, "event", "pull_request"),
            (self.ci_run, "head_branch", "preview"),
            (self.ci_run, "head_sha", "b" * 40),
            (self.ci_run, "path", ".github/workflows/other.yml"),
            (self.ci_run, "conclusion", "cancelled"),
            (self.job, "runner_name", "other"),
            (self.job, "labels", ["self-hosted"]),
            (self.job, "conclusion", "failure"),
            (self.asset, "expired", True),
            (self.asset, "name", "test-recordings"),
            (self.asset, "digest", "sha256:" + "0" * 64),
            (self.release, "draft", True),
            (self.release, "assets", []),
            (self.main, "sha", "c" * 40),
        ]:
            with self.subTest(key=key), patch.dict(target, {key: value}):
                with self.assertRaises(ValueError):
                    replay.publish(self.site, SHA, RUN_ID, site=True)
                self.assertFalse(self.site.exists())

    def test_excludes_extra_files_symlinks_and_unsupported_media(self):
        extra = self.source / "personal.wav"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "Unexpected capture"):
            replay.package(self.source, self.site)
        extra.unlink()
        item = self.source / "daily-report.mp4"
        item.unlink()
        item.symlink_to(self.package / item.name)
        with self.assertRaisesRegex(ValueError, "regular media"):
            replay.package(self.source, self.site)
        item.unlink()
        item.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "MP4"):
            replay.package(self.source, self.site)
        self.assertFalse(self.site.exists())

    def test_rejects_wrong_contents_even_when_zip_digest_matches(self):
        (self.package / "daily-report.mp4").write_bytes(b"xxxxftypchanged")
        self.zip()
        with self.assertRaisesRegex(ValueError, "evidence mismatch"):
            replay.publish(self.site, SHA, RUN_ID, site=True)
        (self.package / "session.sqlite3").touch()
        self.zip()
        with self.assertRaisesRegex(ValueError, "archive contents"):
            replay.publish(self.site, SHA, RUN_ID, site=True)
        self.assertFalse(self.site.exists())

    def test_requires_strix_main_and_a_fresh_output(self):
        for key, value in (("RUNNER_NAME", "other"), ("GITHUB_REF", "refs/tags/old")):
            with (
                self.subTest(key=key),
                patch.dict(os.environ, {key: value}),
                self.assertRaises(ValueError),
            ):
                replay.package(self.source, self.site)
        with self.assertRaises(FileExistsError):
            replay.package(self.source, self.package)
