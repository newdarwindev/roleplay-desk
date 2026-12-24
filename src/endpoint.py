"""One SSH connection owns one recognizer. No listening TCP port."""

import json
import os
import re
import struct
import sys
import time
from pathlib import Path

import numpy as np

RATE = 16000
BLOCK = 640


def read_frames(stream):
    while True:
        header = stream.read(5)
        if not header:
            return
        if len(header) != 5:
            raise ValueError("partial header")
        channel, length = struct.unpack("<BI", header)
        if channel > 1 or length % 2 or length > 65536:
            raise ValueError("invalid frame")
        data = stream.read(length)
        if len(data) != length:
            raise ValueError("partial payload")
        yield channel, data


class Segment:
    def __init__(self):
        self.buf = bytearray()
        self.frames = []
        self.silence = self.voiced = 0
        self.floor = 0.0004

    def push(self, data):
        self.buf.extend(data)
        while len(self.buf) >= 2 * BLOCK:
            a = (
                np.frombuffer(bytes(self.buf[: 2 * BLOCK]), dtype="<i2").astype(
                    np.float32
                )
                / 32768
            )
            del self.buf[: 2 * BLOCK]
            level = float(np.sqrt(np.mean(a * a)))
            active = level > max(0.0015, self.floor * 3)
            if not self.voiced:
                self.floor = 0.97 * self.floor + 0.03 * min(level, 0.004)
                self.frames = self.frames[-6:]
            self.frames.append(a)
            if active:
                self.silence = 0
                self.voiced += 1
            else:
                self.silence += 1
            if self.voiced and (self.silence >= 10 or len(self.frames) >= 200):
                yield from self.finish()

    def finish(self):
        if self.voiced >= 4:
            yield np.concatenate(self.frames)
        self.frames = []
        self.voiced = self.silence = 0


class Roles:
    def __init__(self):
        self.mic = "YOU"

    def classify(self, source, text):
        if source == 0:
            return "INTERVIEWER"
        marker = re.match(r"^\s*(interviewer|candidate)\b", text, re.IGNORECASE)
        if marker:
            self.mic = "INTERVIEWER" if marker[1].lower() == "interviewer" else "YOU"
        return self.mic


def recognize(model, samples):
    chunks, _ = model.transcribe(
        samples,
        language="en",
        beam_size=1,
        temperature=0,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
    )
    return " ".join(c.text.strip() for c in chunks if c.no_speech_prob < 0.85).strip()


def serve(session):

    if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", session):
        raise ValueError("invalid session")
    os.umask(0o077)
    path = Path("sessions") / session
    path.mkdir(parents=True, exist_ok=True)
    journal = (path / "events.jsonl").open("a", buffering=1)

    def emit(role, text, **extra):
        row = json.dumps(dict(at=time.time(), role=role, text=text, **extra))
        print(row, file=journal)
        print(row, flush=True)

    tmp = Path(f".active-{os.getpid()}")
    tmp.write_text(session)
    tmp.replace("active")
    emit("STATUS", "Loading speech recognition")
    from faster_whisper import WhisperModel

    def load(device):
        return WhisperModel(
            "base.en",
            device=device,
            compute_type="float16" if device == "cuda" else "int8",
            cpu_threads=6,
            local_files_only=True,
        )

    device = "cuda" if Path("gpu").exists() and not Path("cpu-only").exists() else "cpu"
    if device == "cuda":
        try:
            model = load(device)
            # Warm the kernels so the first question does not pay initialization cost.
            list(
                model.transcribe(
                    np.zeros(RATE, dtype=np.float32),
                    language="en",
                    beam_size=1,
                    temperature=0,
                )[0]
            )
        except (ValueError, RuntimeError, OSError) as error:
            print(error, file=sys.stderr)
            device = "cpu"
            model = load(device)
    else:
        model = load(device)
    emit("STATUS", "Listening · " + device.upper())
    roles = Roles()
    segments = [Segment(), Segment()]

    def decode(source, audio):
        start = time.monotonic()
        text = recognize(model, audio)
        if text:
            emit(
                roles.classify(source, text),
                text,
                source=source,
                ms=round(1000 * (time.monotonic() - start)),
            )

    for channel, data in read_frames(sys.stdin.buffer):
        for audio in segments[channel].push(data):
            decode(channel, audio)
    for channel, segment in enumerate(segments):
        for audio in segment.finish():
            decode(channel, audio)
    emit("STATUS", "Session ended")


if __name__ == "__main__":
    if Path("gpu").exists() and "ROLEPLAY_LIBS" not in os.environ:
        libraries = list(
            Path(sys.prefix).glob("lib/python*/site-packages/nvidia/*/lib")
        )
        if libraries:
            os.environ["ROLEPLAY_LIBS"] = "1"
            os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(
                [str(lib) for lib in libraries]
                + (
                    [os.environ["LD_LIBRARY_PATH"]]
                    if "LD_LIBRARY_PATH" in os.environ
                    else []
                )
            )
            os.execv(sys.executable, [sys.executable, "-u", *sys.argv])
    serve(sys.argv[1])
