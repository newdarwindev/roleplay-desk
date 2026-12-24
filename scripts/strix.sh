#!/bin/bash
# Run locally on Strix once to prepare the runner account and CPU speech cache.
set -euo pipefail
mkdir -p -m 700 "$HOME/roleplay-desk"
python3 -m venv "$HOME/.roleplay-venv"
"$HOME/.roleplay-venv/bin/pip" install faster-whisper==1.2.1 ctranslate2==4.9.4 numpy==2.5.5 ruff==0.17.8 audioop-lts==0.3.1 playwright==1.66.1
"$HOME/.roleplay-venv/bin/python" -c 'from faster_whisper import WhisperModel; WhisperModel("base.en",device="cpu",compute_type="int8")'
cd "$HOME/roleplay-desk"
curl -fsSL https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav -o reference.wav
echo "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e  reference.wav" | sha256sum -c
