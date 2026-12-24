"""Send the six bundled clips and a quiet delayed copy through the CPU endpoint."""

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import av


def pcm(path):
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with av.open(str(path)) as sound:
        samples = [
            out.to_ndarray().tobytes()
            for frame in sound.decode(audio=0)
            for out in resampler.resample(frame)
        ]
        samples.extend(out.to_ndarray().tobytes() for out in resampler.resample(None))
        return b"".join(samples)


root = Path(__file__).resolve().parents[1]
payload = bytearray()
for number in range(1, 4):
    for role in "qa":
        clip = pcm(root / "mock" / "audio" / f"{role}{number}.mp3") + bytes(32000)
        for i in range(0, len(clip), 640):
            data = clip[i : i + 640].ljust(640, b"\x00")
            mic = clip[i - 1280 : i - 640] if i >= 1280 else bytes(640)
            echo = b"".join(
                struct.pack("<h", n[0] // 10) for n in struct.iter_unpack("<h", mic)
            )
            for channel, block in enumerate([data, echo]):
                payload += struct.pack("<BI", channel, len(block)) + block
with tempfile.TemporaryDirectory() as tmp:
    result = subprocess.check_output(
        [sys.executable, str(root / "src/endpoint.py"), "voice-ci"],
        cwd=tmp,
        input=payload,
        timeout=90,
    )
rows = [json.loads(line) for line in result.splitlines()]
turns = [r for r in rows if r["role"] != "STATUS"]
print([(r["role"], r["text"]) for r in turns])
assert [r["role"] for r in turns] == ["INTERVIEWER", "SAMPLE"] * 3
for row, key in zip(
    turns,
    ["response", "traces", "customers", "database", "release", "load"],
    strict=True,
):
    assert key in row["text"].lower()

# The longer mock has two original prompts. Pauses can split a single question.
payload = bytearray()
for name in ["vacancy", "resume"]:
    clip = pcm(root / "mock" / "audio" / (name + ".mp3")) + bytes(48000)
    for i in range(0, len(clip), 640):
        block = clip[i : i + 640]
        payload += struct.pack("<BI", 0, len(block)) + block
with tempfile.TemporaryDirectory() as tmp:
    result = subprocess.check_output(
        [sys.executable, str(root / "src/endpoint.py"), "longer-ci"],
        cwd=tmp,
        input=payload,
        timeout=90,
    )
prompts = [
    json.loads(line)
    for line in result.splitlines()
    if json.loads(line)["role"] != "STATUS"
]
assert all(e["role"] == "INTERVIEWER" for e in prompts)
words = " ".join(e["text"].lower() for e in prompts)
assert all(word in words for word in ("database", "python", "missing", "measure")), words
print("Both longer mock prompts recognized.")
