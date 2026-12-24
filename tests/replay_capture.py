"""Replay a two-track demo recording over the actual relay without playing sound."""

import json
import secrets
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def channel(n):
    return subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            sys.argv[1],
            "-map",
            f"0:a:{n}",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ]
    )


tracks = [channel(0), channel(1)]
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / ("echo-test-" + secrets.token_hex(8))
    folder.mkdir()
    proc = subprocess.Popen(
        [sys.executable, "scripts/relay.py", str(folder)], stdin=subprocess.PIPE
    )
    for i in range(0, max(map(len, tracks)), 640):
        for n, track in enumerate(tracks):
            chunk = track[i : i + 640].ljust(640, b"\x00")
            proc.stdin.write(struct.pack("<4I", n, 16000, 2, len(chunk)) + chunk)
    proc.stdin.close()
    assert proc.wait(timeout=50) == 0
    rows = [
        json.loads(line)
        for line in (folder / "captions.jsonl").read_text().splitlines()
    ]
    for r in rows:
        print(r["role"], r["text"])
    assert [r["role"] for r in rows if r["role"] != "STATUS"] == [
        "INTERVIEWER",
        "SAMPLE",
    ] * 3
    assert rows[-1]["text"] == "Session ended"
