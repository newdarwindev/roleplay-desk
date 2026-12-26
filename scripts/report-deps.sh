#!/bin/bash
# Keep PDF dependencies out of the recorder and the user's Python installation.
set -euo pipefail
cd "$(dirname "$0")/.."
target="${1:-build/report-deps}"
python="${2:-/usr/bin/python3}"
# Pillow has a native extension. Keep distinct Python builds side by side.
abi=$("$python" -c 'import sys; print(sys.implementation.cache_tag)')
"$python" -m pip install --disable-pip-version-check --no-input \
  --only-binary=:all: --no-compile --upgrade --target "$target/$abi" \
  -r scripts/report-requirements.txt
