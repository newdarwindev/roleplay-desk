"""Play the shipped prompt bank over HTTPS. Never open the microphone or a website."""

import json
import secrets
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.client import Client
from scripts.questions import question, response


def waveform(item):
    filename = ROOT / "mock/audio/short" / (item["id"] + ".mp3")
    if shutil.which("ffmpeg"):
        pcm = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(filename),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ]
        )
    else:
        import av

        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        with av.open(str(filename)) as audio:
            chunks = [
                part.to_ndarray().tobytes()
                for frame in audio.decode(audio=0)
                for part in resampler.resample(frame)
            ]
            chunks.extend(
                part.to_ndarray().tobytes() for part in resampler.resample(None)
            )
            pcm = b"".join(chunks)
    return pcm


def transcribe(client, item):
    pcm = waveform(item) + bytes(38400)
    rows = []
    for offset in range(0, len(pcm), 48000):
        block = pcm[offset : offset + 48000]
        rows.extend(client.audio(struct.pack("<BI", 0, len(block)) + block))
    deadline = time.monotonic() + 4
    settle = time.monotonic() + 0.35
    while time.monotonic() < deadline and (not rows or time.monotonic() < settle):
        time.sleep(0.05)
        results = client.audio(b"")
        if results:
            rows.extend(results)
            settle = time.monotonic() + 0.35
    return rows


def main():
    bank = json.loads((ROOT / "mock/questions.json").read_text())
    selected = sys.argv[1:]
    client = Client()
    assert not client.request("health")["busy"]
    client.start("questions-" + secrets.token_hex(8))
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if any(e["text"].startswith("Listening") for e in client.audio(b"")):
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("Recognizer did not start")
        for item in bank:
            if selected and item["id"] not in selected:
                continue
            events = transcribe(client, item)
            prompt = question(events, item)
            assert prompt, item["id"]
            key = str(prompt["at"])
            client.answer(key, response(item), "ready", "mock")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                state = client.request("context")
                view = state.get("display", {})
                if view.get("question") == key and view.get("phase") == "ready":
                    assert state["response"]["text"] == response(item)
                    assert view["math"] and view["total_words"] >= 3, item["id"]
                    assert view["detail"] == (
                        "math" if item["detail"].startswith("$") else "code"
                    ), item["id"]
                    break
                time.sleep(0.12)
            else:
                raise TimeoutError("Display missed " + item["id"])
            print(json.dumps({"id": item["id"], "events": events}), flush=True)
    finally:
        result = client.stop()
        assert result["exit"] == 0 and not client.request("health")["busy"]


if __name__ == "__main__":
    main()
