"""Replay an existing fixture through the installed app's actual HTTPS relay."""

import json
import secrets
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

fixture = Path(sys.argv[1])
relay = (
    Path.home() / "Applications/Roleplay Desk.app/Contents/Resources/scripts/relay.py"
)
with tempfile.TemporaryDirectory(prefix="fixture-") as tmp:
    root = Path(tmp)
    session = root / ("replay-1-" + secrets.token_hex(8))
    session.mkdir()
    payload = bytearray()
    for channel, enc, rate, size in [(0, "f32le", 48000, 4), (1, "s16le", 44100, 2)]:
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(fixture),
                "-ar",
                str(rate),
                "-ac",
                "1",
                "-f",
                enc,
                "-",
            ]
        )
        for i in range(0, len(raw), size * 512):
            chunk = raw[i : i + size * 512]
            payload += struct.pack("<4I", channel, rate, size, len(chunk)) + chunk
    subprocess.run(
        [
            "/usr/bin/python3",
            str(Path(sys.argv[2]) if len(sys.argv) > 2 else relay),
            str(session),
        ],
        input=payload,
        check=True,
        timeout=35,
    )
    rows = [
        json.loads(s) for s in (session / "captions.jsonl").read_text().splitlines()
    ]
    print(rows)
    assert rows[-1]["text"] == "Session ended"
    for role in ("YOU", "INTERVIEWER"):
        assert any(r["role"] == role and "country" in r["text"] for r in rows)
