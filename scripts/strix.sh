#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
ssh strix 'set -e
mkdir -p -m 700 ~/roleplay-desk
python3 -m venv ~/.roleplay-venv
~/.roleplay-venv/bin/pip install faster-whisper==1.2.1 ctranslate2==4.9.4 numpy==2.5.5 ruff==0.17.8 audioop-lts==0.3.1 playwright==1.66.1
~/.roleplay-venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel(\"base.en\",device=\"cpu\",compute_type=\"int8\")"'
mkdir -p build
curl -fsSL https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav -o build/reference.wav
echo "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e  build/reference.wav" | shasum -a 256 -c
scp src/endpoint.py src/desk.py build/reference.wav strix:roleplay-desk/
