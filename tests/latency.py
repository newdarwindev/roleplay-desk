"""Pace reference speech through the installed relay and time final caption arrival."""

import json
import secrets
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from release_resources import APP

relay = APP / "scripts/relay.py"
with tempfile.TemporaryDirectory() as tmp, wave.open(sys.argv[1]) as w:
    root = Path(tmp) / ("paced-replay-" + secrets.token_hex(8))
    root.mkdir()
    log = root / "captions.jsonl"
    proc = subprocess.Popen(
        [sys.executable, "-B", str(relay), str(root)], stdin=subprocess.PIPE
    )
    audio = w.readframes(w.getnframes())
    start = time.monotonic()
    seen = 0
    last = None
    try:
        for i in range(len(audio) // 640 + 150):
            frame = audio[i * 640 : (i + 1) * 640].ljust(640, b"\x00")
            proc.stdin.write(struct.pack("<4I", 0, 16000, 2, 640) + frame)
            proc.stdin.flush()
            t = time.monotonic() - start
            if log.exists():
                rows = log.read_text().splitlines()
                for line in rows[seen:]:
                    row = json.loads(line)
                    print(round(t, 3), row["text"], flush=True)
                    if "your country" in row["text"].lower():
                        last = t
                seen = len(rows)
            time.sleep(max(0, start + (i + 1) * 0.02 - time.monotonic()))
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
    assert proc.returncode == 0
    assert last is not None and last > 9
    print("Last caption after WAV end (s)", round(last - len(audio) / 32000, 3))
