"""Repeat an unacknowledged audio batch across two HTTPS connections."""

import secrets
import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.client import Client

session = Client()
session.start("reconnect-" + secrets.token_hex(8))
rows = []
try:
    with wave.open(sys.argv[1]) as fixture:
        while chunk := fixture.readframes(3200):
            batch = struct.pack("<BI", 0, len(chunk)) + chunk
            rows += session.audio(batch)
            if session.number == 4:
                session.http.close()
                session.number -= 1
                rows += session.audio(batch)
finally:
    result = session.stop()
    rows += result["events"]
assert result["exit"] == 0
assert sum("Listening" in row["text"] for row in rows) == 1
assert any("country" in row["text"] for row in rows)
assert rows[-1]["text"] == "Session ended"
print("HTTPS resumed in the same worker, transcribed and stopped.")
