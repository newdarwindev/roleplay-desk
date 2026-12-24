import json
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

with wave.open(sys.argv[1]) as w:
    assert w.getframerate() == 16000 and w.getnchannels() == 1
    audio = w.readframes(w.getnframes())
payload = bytearray()
for source in (0, 1):
    for i in range(0, len(audio), 3200):
        part = audio[i : i + 3200]
        payload.extend(struct.pack("<BI", source, len(part)) + part)
with tempfile.TemporaryDirectory() as tmp:
    script = Path(__file__).resolve().parents[1] / "src/endpoint.py"
    result = subprocess.check_output(
        [sys.executable, str(script), "ci"], input=payload, cwd=tmp, timeout=60
    )
    rows = [json.loads(line) for line in result.splitlines()]
    assert rows[-1]["text"] == "Session ended"
    for role in ("INTERVIEWER", "YOU"):
        words = " ".join(r["text"] for r in rows if r["role"] == role)
        assert "country" in words and "Americans" in words, words
        print(role, words)
