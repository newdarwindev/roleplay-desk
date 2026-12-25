"""Check the deployment probes without touching the service or using the network."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1] / "deploy/probe.sh"
FAKE_CURL = """#!/bin/bash
set -eu
printf '%s\\n' "$*" >> attempts
attempt=$(wc -l < attempts)
code=$(sed -n "${attempt}p" results)
if [[ "$code" == 0 ]]; then
  printf 'complete'
else
  printf 'partial'
  exit "${code:-99}"
fi
"""


class DeploymentProbeTest(unittest.TestCase):
    def probe(self, codes, startup=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in [("curl", FAKE_CURL), ("sleep", "#!/bin/bash\nexit 0\n")]:
                utility = root / name
                utility.write_text(body)
                utility.chmod(0o700)
            (root / "results").write_text("".join(f"{code}\n" for code in codes))
            target = root / "answer"
            target.write_text("previous")
            result = subprocess.run(
                [str(PROBE), "trust.pem", "/v1/health", str(target)]
                + (["--startup"] if startup else []),
                env={**os.environ, "PATH": directory + os.pathsep + os.environ["PATH"]},
                check=False,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=6,
            )
            attempts = (root / "attempts").read_text().splitlines()
            self.assertEqual(
                set(attempts),
                {
                    (
                        "--ipv4 --fail --silent --show-error --max-time 5 --cacert "
                        "trust.pem https://roleplay-desk.local:47652/v1/health"
                    )
                },
            )
            self.assertFalse(list(root.glob("*.partial.*")))
            self.assertEqual(
                target.read_text(), "previous" if result.returncode else "complete"
            )
            return result.returncode, len(attempts)

    def test_retries_discovery_and_interrupted_connections(self):
        for code in (6, 7, 28, 52, 56):
            with self.subTest(code=code):
                self.assertEqual(self.probe([code, 0]), (0, 2))

    def test_http_and_certificate_rejections_abort(self):
        for code in (22, 35, 60, 77):
            with self.subTest(code=code):
                self.assertEqual(self.probe([code, 0]), (code, 1))

    def test_unavailable_service_has_a_finite_deadline(self):
        self.assertEqual(self.probe([28] * 3 + [0]), (28, 3))
        self.assertEqual(self.probe([7] * 4 + [0], startup=True), (0, 5))
        self.assertEqual(self.probe([6] * 15 + [0], startup=True), (6, 15))
