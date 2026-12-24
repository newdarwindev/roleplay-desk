"""Drop this test's SSH child only and verify the relay starts a fresh endpoint."""

import json
import os
import signal
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "disconnect-test"
    root.mkdir()
    log = root / "captions.jsonl"
    proc = subprocess.Popen(
        [sys.executable, "scripts/relay.py", str(root)], stdin=subprocess.PIPE
    )
    try:
        silence = struct.pack("<4I", 1, 16000, 2, 3200) + bytes(3200)
        for _ in range(80):
            proc.stdin.write(silence)
            proc.stdin.flush()
            if log.exists() and "Listening" in log.read_text():
                break
            time.sleep(0.1)
        assert "Listening" in log.read_text()
        child = int(
            subprocess.check_output(["pgrep", "-P", str(proc.pid), "-x", "ssh"])
        )
        os.kill(child, signal.SIGTERM)
        time.sleep(0.25)
        with wave.open(sys.argv[1]) as w:
            while chunk := w.readframes(1600):
                proc.stdin.write(struct.pack("<4I", 0, 16000, 2, len(chunk)) + chunk)
        proc.stdin.close()
        assert proc.wait(timeout=30) == 0
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        assert sum("Listening" in row["text"] for row in rows) == 2, rows
        assert any("country" in row["text"] for row in rows)
        assert rows[-1]["text"] == "Session ended"
        print("Reconnected, transcribed and stopped.")
    finally:
        if proc.poll() is None:
            proc.terminate()
