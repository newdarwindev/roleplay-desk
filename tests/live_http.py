"""Release acceptance on Strix or a client. Use existing speech, never a live mic."""

import secrets
import struct
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.client import Client, Unavailable


def verify(filename):
    with wave.open(filename) as w:
        assert (
            w.getframerate() == 16000
            and w.getnchannels() == 1
            and w.getsampwidth() == 2
        )
        data = w.readframes(w.getnframes()) + bytes(64000)
    c = Client()
    assert c.request("health")["busy"] is False
    sid = "release-" + secrets.token_hex(8)
    c.start(sid)
    rows = []
    try:
        assert Client().request("health")["busy"]
        until = time.monotonic() + 20
        while not any(row["text"].startswith("Listening") for row in rows):
            assert time.monotonic() < until, "Recognizer did not load"
            rows += c.audio(b"")
            time.sleep(0.08)
        print(rows[-1]["text"])
        for channel in (0, 1):
            for i in range(0, len(data), 16000):
                part = data[i : i + 16000]
                rows += c.audio(struct.pack("<BI", channel, len(part)) + part)
            # Make an ordinary new HTTPS connection mid-session.
            c.http.close()
        until = time.monotonic() + 18

        def identified(role):
            return any(
                r["role"] == role and "country" in r["text"].lower() for r in rows
            )

        while not identified("INTERVIEWER") or not identified("YOU"):
            assert time.monotonic() < until, "Missing audio channel"
            rows += c.audio(b"")
            time.sleep(0.08)
        q = c.request("context")["question_at"]
        for text, phase in (
            ("", "waiting"),
            ("Release check", "streaming"),
            ("Release check complete", "ready"),
        ):
            c.answer(q, text, phase)
            reply = c.request("context")["response"]
            assert reply["phase"] == phase and reply["text"] == text
        try:
            Client().request("context")
        except Unavailable:
            pass
        else:
            raise AssertionError("Anonymous context read succeeded")
    finally:
        result = c.stop()
    assert result["exit"] == 0 and result["events"][-1]["text"] == "Session ended"
    assert Client().request("health")["busy"] is False
    print(
        "Verified dynamic startup, both audio channels, reconnect, manual answer states and shutdown."
    )


if __name__ == "__main__":
    verify(sys.argv[1])
