#!/bin/bash
set -euo pipefail
source "$HOME/.roleplay-venv/bin/activate"
ruff check src scripts tests
npm ci --prefix panel --ignore-scripts --no-audit --no-fund
npm run build --prefix panel
scripts/report-deps.sh build/report-deps "$(command -v python)"
python -m unittest discover -s tests -v
python tests/speech.py "$HOME/roleplay-desk/reference.wav"
python tests/mock_speech.py
python tests/browser.py
python tests/linked_mock.py
python tests/report_browser.py
python tests/practice_pilot.py
python tests/practice_matrix.py
python tests/practice_composer.py
python tests/practice_board.py
python tests/practice_compare.py
python tests/practice_progress.py
python tests/practice_visible_prompt.py
python tests/practice_display.py
python tests/panel.py --desktop
python tests/companion_view.py
python - <<'PYTHON'
from tempfile import TemporaryDirectory
import subprocess
with TemporaryDirectory() as path:
    subprocess.run(["xvfb-run","-a","-s","-screen 0 1920x1080x24","dbus-run-session","--","bash","tests/desktop.sh",path],check=True)
PYTHON
