#!/bin/bash
set -euo pipefail
source "$HOME/.roleplay-venv/bin/activate"
ruff check src scripts tests
python -m unittest discover -s tests -v
python tests/speech.py "$HOME/roleplay-desk/reference.wav"
python tests/mock_speech.py
python tests/browser.py
