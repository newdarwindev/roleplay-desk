#!/bin/bash
set -euo pipefail
source "$HOME/.roleplay-venv/bin/activate"
ruff check src scripts tests
npm ci --prefix panel --ignore-scripts --no-audit --no-fund
npm run build --prefix panel
python -m unittest discover -s tests -v
python tests/speech.py "$HOME/roleplay-desk/reference.wav"
python tests/mock_speech.py
python tests/browser.py
python tests/linked_mock.py
python tests/panel.py --desktop
python tests/companion_view.py
python - <<'PYTHON'
from tempfile import TemporaryDirectory
import subprocess
with TemporaryDirectory() as path:
    subprocess.run(["xvfb-run","-a","-s","-screen 0 1920x1080x24","dbus-run-session","--","bash","tests/desktop.sh",path],check=True)
PYTHON
