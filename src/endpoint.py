"""Read framed audio from the on-demand HTTP worker and write caption events."""

import json
import os
import re
import struct
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

if __package__:
    from . import telemetry
else:
    import telemetry

SAMPLE_REPLIES = [
    "Comparing traces from both versions shows which step slowed down.",
    "Check database compatibility first, then roll back a small share of traffic.",
    "A load test can block any release that exceeds the latency budget.",
]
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


class SpeakerGate:
    """Keep low-level speaker spill out of mic captions only, never the recording."""

    def __init__(self):
        self.hold = 0

    def filter(self, channel, data):
        if not data:
            return data
        samples = np.frombuffer(data, dtype="<i2").astype(np.float32)
        rms = float(np.sqrt(np.mean(samples * samples))) / 32768
        if channel == 0 and rms > 0.001:
            self.hold = RATE // 4
        elif channel == 1 and self.hold > 0:
            self.hold = max(0, self.hold - len(samples))
            if rms < 0.014:
                return bytes(len(data))
        return data


class Segment:
    def __init__(self, pause=10):
        self.pause = pause
        self.buf = bytearray()
        self.frames = []
        self.silence = self.voiced = self.overlap = 0
        self.floor = 0.0004

    @property
    def over_speakers(self):
        # Require at least 120 ms of voiced overlap and a substantial fraction
        # of the utterance. A reply starting as playback ends is still speech.
        return self.overlap >= 3 and self.overlap * 3 >= self.voiced

    def push(self, data, *, speaker=False):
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
                if speaker:
                    self.overlap += 1
            else:
                self.silence += 1
            if self.voiced and (self.silence >= self.pause or len(self.frames) >= 200):
                yield from self.finish()

    def finish(self):
        if self.voiced >= 4:
            yield np.concatenate(self.frames)
        self.frames = []
        self.voiced = self.silence = self.overlap = 0


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def matches(a, b):
    x, y = words(a), words(b)
    if min(len(x), len(y)) < 3:
        return x == y
    common = SequenceMatcher(None, x, y).find_longest_match().size
    return (
        common >= min(len(x), len(y)) and 2 * common >= max(len(x), len(y))
    ) or SequenceMatcher(None, x, y).ratio() >= 0.72


def question_spill(text, playback):
    """A loud question can reach the mic with its opening words clipped."""
    heard, prompt = words(text), words(playback)
    if (
        len(heard) != len(prompt)
        or len(prompt) < 4
        or prompt[0] not in {"how", "what", "which", "where", "when", "why", "who"}
        or heard[2:] != prompt[2:]
        or len("".join(prompt[2:])) < 10
        or any(
            t in {"interviewer", "candidate", "no", "not", "never"} or not t.isalpha()
            for t in heard[:2] + prompt[:2]
        )
    ):
        return False
    return SequenceMatcher(None, "".join(heard), "".join(prompt)).ratio() >= 0.78


class Captions:
    """Compare overlapping transcripts using audio bytes as a clock, even on replay."""

    def __init__(self, emit):
        self.emit = emit
        self.position = 0
        self.playback = []
        self.pending = []
        self.roles = Roles()

    @property
    def recent(self):
        # Keep the original matching window for ordinary mic replies.
        return [(p, t) for p, t in self.playback if self.position - p <= RATE * 6]

    def spill(self, text, overlap, *, at=None):
        position = self.position if at is None else at
        return overlap and any(
            position - pos <= RATE * 12 and question_spill(text, other)
            for pos, other in self.playback
        )

    def advance(self, length):
        self.position += length
        # Match against the mic segment's end, before removing old playback.
        # A large frame can move the clock past both the hold and echo windows.
        while self.pending and self.position - self.pending[0][0] >= RATE:
            at, text, ms, overlap = self.pending.pop(0)
            if not self.spill(text, overlap, at=at) and not any(
                at - pos <= RATE * 6 and matches(text, other)
                for pos, other in self.playback
            ):
                self.emit(self.roles.classify(1, text), text, source=1, ms=ms)
        # Interleaved 16-bit mono inputs advance by four bytes per sample pair.
        # Keep three seconds of history for the earliest pending mic segment.
        oldest = self.pending[0][0] if self.pending else self.position
        self.playback = [
            (pos, txt) for pos, txt in self.playback if oldest - pos <= RATE * 12
        ]

    def add(self, source, text, ms, *, overlap=False):
        if source == 0:
            self.playback.append((self.position, text))
            self.emit(self.roles.classify(source, text), text, source=source, ms=ms)
        else:
            self.pending.append((self.position, text, ms, overlap))

    def finish(self):
        self.advance(RATE)


class Roles:
    def __init__(self):
        self.mic = "YOU"

    def classify(self, source, text):
        if source == 0:
            # The six offline clips share one system channel. Only the known
            # sample replies are marked separately from ordinary browser speech.
            if any(matches(text, reply) for reply in SAMPLE_REPLIES):
                return "SAMPLE"
            return "INTERVIEWER"
        marker = re.match(r"^\s*(interviewer|candidate)\b", text, re.IGNORECASE)
        if marker:
            self.mic = "INTERVIEWER" if marker[1].lower() == "interviewer" else "YOU"
        return self.mic


def plausible(text):
    tokens = words(text)
    if len(tokens) > 80:
        return False
    for length in range(1, 9):
        for start in range(len(tokens) - length * 4 + 1):
            if tokens[start : start + length] * 4 == tokens[start : start + length * 4]:
                return False
    return True


def recognize(model, samples):
    chunks, _ = model.transcribe(
        samples,
        language="en",
        beam_size=3 if getattr(model, "desk_small", False) else 1,
        temperature=0,
        max_new_tokens=96,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
    )
    text = " ".join(c.text.strip() for c in chunks if c.no_speech_prob < 0.85).strip()
    return text if plausible(text) else ""


class MicProgress:
    """Disposable partials for the local reader. Never emit a provisional caption."""

    def __init__(self, directory):
        self.file = directory / "partial.json"
        self.answer = directory / "response.json"
        self.question = ""
        self.next_frame = 14
        self.next_time = 0.0

    def reset(self, question=None):
        if question is not None:
            self.question = question
        self.file.unlink(missing_ok=True)
        self.next_frame = 14

    def preview(self, model, mic, captions, heartbeat):
        count = len(mic.frames)
        now = time.monotonic()
        if (
            not self.question
            or captions.roles.mic != "YOU"
            or mic.voiced < 8
            or mic.silence > 5
            or count < self.next_frame
            or now < self.next_time
        ):
            return
        self.next_frame = count + 12
        reply = telemetry.load(self.answer)
        if reply.get("question", "").split("~")[0] != self.question or reply.get(
            "phase"
        ) not in (
            "streaming",
            "ready",
        ):
            return
        self.next_time = now + (0.50 if getattr(model, "desk_small", False) else 1.0)
        heartbeat("Transcribing mic")
        text = recognize(model, np.concatenate(mic.frames))
        self.show(
            text,
            captions,
            round(1000 * (time.monotonic() - now)),
            overlap=mic.over_speakers,
        )

    def show(self, text, captions, ms, *, overlap=False):
        if not text or not self.question or captions.roles.mic != "YOU":
            return
        if re.match(r"^\s*interviewer\b", text, re.IGNORECASE):
            self.reset()
            return
        if captions.spill(text, overlap) or any(
            matches(text, other)
            or (
                len(words(text)) >= 2
                and words(other)[: len(words(text))] == words(text)
            )
            for _, other in captions.recent
        ):
            self.reset()
            return
        telemetry.write(
            self.file,
            {"question": self.question, "at": time.time(), "text": text, "ms": ms},
        )


def serve(session):

    if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", session):
        raise ValueError("invalid session")
    os.umask(0o077)
    path = Path("sessions") / session
    path.mkdir(parents=True, exist_ok=True)
    journal = (path / "events.jsonl").open("a", buffering=1)

    progress = MicProgress(path)

    def emit(role, text, **extra):
        now = time.time()
        if role == "INTERVIEWER":
            progress.reset(str(now))
        elif role == "YOU" or role == "SAMPLE" or text == "Session ended":
            progress.reset()
        row = json.dumps(dict(at=now, role=role, text=text, **extra))
        print(row, file=journal)
        print(row, flush=True)

    tmp = Path(f".active-{os.getpid()}")
    tmp.write_text(session)
    tmp.replace("active")
    emit("STATUS", "Loading speech recognition")
    from faster_whisper import WhisperModel

    def load(device):
        small = device == "cuda" and Path("small-en").exists()
        model = WhisperModel(
            "small.en" if small else "base.en",
            device=device,
            compute_type="float16" if device == "cuda" else "int8",
            cpu_threads=6,
            local_files_only=True,
        )

        model.desk_small = small
        return model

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
    captions = Captions(emit)
    segments = [Segment(pause=17), Segment(pause=15)]
    gate = SpeakerGate()

    last_update = 0.0
    previous = ""

    def heartbeat(state):
        nonlocal last_update, previous
        now = time.time()
        if previous == state and now - last_update < 0.75:
            return
        tmp = path / f".audio-{os.getpid()}"
        tmp.write_text(json.dumps({"state": state, "at": now}))
        tmp.replace(path / "audio.json")
        last_update, previous = now, state

    heartbeat("Listening")

    def decode(source, audio):
        heartbeat("Transcribing mic" if source else "Transcribing browser audio")
        start = time.monotonic()
        text = recognize(model, audio)
        ms = round(1000 * (time.monotonic() - start))
        overlap = source == 1 and segments[1].over_speakers
        if source == 1:
            progress.next_frame = 14
            if not text:
                progress.reset()
            elif not gate.hold and not segments[0].voiced:
                progress.show(text, captions, ms, overlap=overlap)
        if text:
            captions.add(source, text, ms, overlap=overlap)

    for channel, data in read_frames(sys.stdin.buffer):
        captions.advance(len(data))
        speaker = channel == 1 and gate.hold > 0
        for audio in segments[channel].push(
            gate.filter(channel, data), speaker=speaker
        ):
            decode(channel, audio)
        if segments[0].voiced:
            heartbeat("Interviewer speaking")
        elif segments[1].voiced:
            if channel == 1 and not gate.hold:
                progress.preview(model, segments[1], captions, heartbeat)
            heartbeat("Mic speech detected")
        else:
            heartbeat("Listening")
    for channel, segment in enumerate(segments):
        for audio in segment.finish():
            decode(channel, audio)
    captions.finish()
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
