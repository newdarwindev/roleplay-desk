"""macOS audio relay. Keep the recorder independent of network latency."""

import array
import audioop
import http.client
import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from .client import (
        MAX_PCM_AUDIO,
        MAX_WIRE_AUDIO,
        Client,
        Unavailable,
        write_private,
    )
else:
    from client import MAX_PCM_AUDIO, MAX_WIRE_AUDIO, Client, Unavailable, write_private


PCM_CHANNELS = 2
PCM_RATE = 16000
PCM_WIDTH = 2
BUFFER_PCM_BYTES = 120 * PCM_CHANNELS * PCM_RATE * PCM_WIDTH
FRAME_HEADER_BYTES = 5
MAX_FRAME_PCM_BYTES = 65536
DEFLATE_FRAGMENT_BYTES = MAX_WIRE_AUDIO - 1024
FILL_WINDOW = 0.08
# A final send can include the eight-second socket timeout, retries and
# recognizer backpressure before stop gets its separate 24-second deadline.
DRAIN_SECONDS = 60


@contextmanager
def relay_activity():
    """Keep the Mac awake through capture, audio drain and local export."""
    guard = None
    if sys.platform == "darwin":
        try:
            # Bind to the relay PID so even an abrupt exit releases the
            # assertion. Leave the display, lock screen and settings alone.
            guard = subprocess.Popen(
                ["/usr/bin/caffeinate", "-is", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            print("Idle sleep protection unavailable", file=sys.stderr, flush=True)
    try:
        yield guard
    finally:
        if guard is not None:
            guard.terminate()
            try:
                guard.wait(timeout=2)
            except subprocess.TimeoutExpired:
                guard.kill()
                guard.wait()


class FrameBuffer:
    """Ordered PCM queue with an explicit byte cap and lossless close."""

    def __init__(self, max_bytes=BUFFER_PCM_BYTES):
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("Buffer capacity must be positive")
        self.max_bytes = max_bytes
        self._frames = deque()
        self._bytes = 0
        self._closed = False
        self._condition = threading.Condition()
        self.source_bytes = [0, 0]
        self.peak_bytes = self.dropped = self.retries = 0
        self.failure = None
        self.endpoint_exit = None

    def summary(self):
        """A content-free record, including failures before the first caption."""
        with self._condition:
            return {
                "source_bytes": self.source_bytes.copy(),
                "peak_bytes": self.peak_bytes,
                "unacknowledged_bytes": self._bytes,
                "dropped": self.dropped,
                "retries": self.retries,
                "endpoint_exit": self.endpoint_exit,
                "failure": self.failure,
            }

    @property
    def buffered_bytes(self):
        with self._condition:
            return self._bytes

    def put(self, frame):
        frame = bytes(frame)
        if len(frame) < FRAME_HEADER_BYTES:
            raise ValueError("Invalid framed PCM")
        if frame[0] > 1:
            raise ValueError("Invalid PCM channel")
        length = struct.unpack("<I", frame[1:FRAME_HEADER_BYTES])[0]
        if length != len(frame) - FRAME_HEADER_BYTES or length % PCM_WIDTH:
            raise ValueError("Invalid framed PCM length")
        if not length:
            return False
        with self._condition:
            if self._closed:
                raise RuntimeError("Frame buffer is closed")
            if self._bytes + length > self.max_bytes:
                raise BufferError("PCM backlog reached its 120-second capacity")
            self._frames.append(frame)
            self._bytes += length
            self.source_bytes[frame[0]] += length
            self.peak_bytes = max(self.peak_bytes, self._bytes)
            self._condition.notify()
            return True

    def get(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + max(0, timeout)
        with self._condition:
            while not self._frames:
                if self._closed:
                    return None
                if deadline is None:
                    self._condition.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    self._condition.wait(remaining)
            frame = self._frames.popleft()
            return frame

    def acknowledge(self, pcm_bytes):
        if type(pcm_bytes) is not int or pcm_bytes < 0:
            raise ValueError("Invalid acknowledged PCM size")
        with self._condition:
            if pcm_bytes > self._bytes:
                raise ValueError("Acknowledged more PCM than the buffer contains")
            self._bytes -= pcm_bytes

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()


def _frame_parts(frame, fragment_bytes):
    if len(frame) < FRAME_HEADER_BYTES:
        raise ValueError("Invalid framed PCM")
    source = frame[0]
    length = struct.unpack("<I", frame[1:FRAME_HEADER_BYTES])[0]
    pcm = frame[FRAME_HEADER_BYTES:]
    if source > 1 or length != len(pcm) or length % PCM_WIDTH:
        raise ValueError("Invalid framed PCM length")
    if len(frame) <= fragment_bytes + FRAME_HEADER_BYTES:
        return (frame,)
    size = max(2, fragment_bytes - fragment_bytes % 2)
    return tuple(
        struct.pack("<BI", source, len(pcm[offset : offset + size]))
        + pcm[offset : offset + size]
        for offset in range(0, len(pcm), size)
    )


def pcm_payload_bytes(batch):
    total = 0
    offset = 0
    while offset < len(batch):
        if len(batch) - offset < FRAME_HEADER_BYTES:
            raise ValueError("Invalid framed PCM batch")
        source = batch[offset]
        length = struct.unpack("<I", batch[offset + 1 : offset + FRAME_HEADER_BYTES])[0]
        offset += FRAME_HEADER_BYTES
        if source > 1 or length % PCM_WIDTH or length > len(batch) - offset:
            raise ValueError("Invalid framed PCM batch")
        total += length
        offset += length
    return total


def packets(stream):
    states = {}
    while True:
        header = stream.read(16)
        if not header:
            return
        if len(header) != 16:
            raise ValueError("Truncated PCM header")
        source, rate, size, length = struct.unpack("<4I", header)
        if (
            source > 1
            or size not in (2, 4)
            or length > 1048576
            or not rate
            or length % size
        ):
            raise ValueError("Invalid PCM header")
        raw = stream.read(length)
        if len(raw) != length:
            raise ValueError("Truncated PCM payload")
        if size == 4:
            raw = array.array(
                "h", (int(max(-1, min(1, x)) * 32767) for x in array.array("f", raw))
            ).tobytes()
        pcm, states[source] = audioop.ratecv(
            raw, 2, 1, rate, 16000, states.get(source), 1, 1
        )
        yield struct.pack("<BI", source, len(pcm)) + pcm


def batches(frames, audio_deflate=False):
    """Batch in order, pacing normally and draining buffered frames promptly."""
    raw_limit = MAX_PCM_AUDIO if audio_deflate else MAX_WIRE_AUDIO
    fragment_limit = min(
        MAX_FRAME_PCM_BYTES,
        DEFLATE_FRAGMENT_BYTES
        if audio_deflate
        else MAX_WIRE_AUDIO - FRAME_HEADER_BYTES,
    )
    pending = deque()
    while True:
        parts = []
        raw_size = 0
        deadline = time.monotonic() + FILL_WINDOW
        ended = False
        while True:
            if pending:
                frame = pending.popleft()
            else:
                try:
                    frame = frames.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    if parts:
                        break
                    yield b""
                    break
            if frame is None:
                ended = True
                break
            pieces = _frame_parts(frame, fragment_limit)
            if len(pieces) > 1:
                pending.extendleft(reversed(pieces))
                continue
            if raw_size + len(frame) > raw_limit:
                if not parts:
                    raise ValueError("A PCM frame exceeds the negotiated audio limit")
                pending.appendleft(frame)
                break
            parts.append(frame)
            raw_size += len(frame)
            if raw_size >= raw_limit:
                break
        if parts:
            batch = b"".join(parts)
            if audio_deflate and len(zlib.compress(batch, 1)) > MAX_WIRE_AUDIO:
                low, high, keep = 1, len(parts) - 1, 0
                while low <= high:
                    middle = (low + high) // 2
                    prefix = b"".join(parts[:middle])
                    if len(zlib.compress(prefix, 1)) <= MAX_WIRE_AUDIO:
                        keep = middle
                        low = middle + 1
                    else:
                        high = middle - 1
                if not keep:
                    raise ValueError("A PCM frame exceeds the compressed audio limit")
                pending.extendleft(reversed(parts[keep:]))
                batch = b"".join(parts[:keep])
            yield batch
        if ended and not pending:
            return


def store_events(output, events):
    for event in events:
        print(json.dumps(event), file=output, flush=True)


def recorder_load():
    """Sample the recorder and relay without sending process details."""
    ids = [os.getpid()]
    if os.environ.get("ROLEPLAY_RECORDER_PID") == str(os.getppid()):
        ids.append(os.getppid())
    try:
        data = subprocess.check_output(
            ["/bin/ps", "-p", ",".join(map(str, ids)), "-o", "pcpu=,rss="],
            env={"LC_ALL": "C"},
            text=True,
            timeout=0.5,
        )
        entries = [line.split() for line in data.splitlines() if line.strip()]
        return {
            "X-Cpu-Tenths": str(round(10 * sum(float(e[0]) for e in entries))),
            "X-Rss-Kib": str(sum(int(e[1]) for e in entries)),
        }
    except (ValueError, OSError, subprocess.SubprocessError):
        return {}


def transmit(frames, directory):
    link = directory.parent / ".connection.json"
    delivery = directory.parent / ".delivery.json"
    captions = directory / "captions.jsonl"
    client = None
    state = None
    stage = "startup"

    def owns_link():
        try:
            return state is not None and json.loads(link.read_text()) == state
        except (OSError, ValueError):
            return False

    try:
        client = Client()
        state = client.start(directory.name)
        try:
            write_private(link, state)
            delivery.unlink(missing_ok=True)
            measured = 0
            print("transport https", file=sys.stderr, flush=True)
            stage = "audio"
            with captions.open("a") as output:
                for batch in batches(
                    frames, audio_deflate=getattr(client, "audio_deflate", False)
                ):
                    if sys.platform == "darwin" and time.monotonic() - measured >= 1:
                        client.headers.update(recorder_load())
                        measured = time.monotonic()
                    client.headers["X-Dropped"] = str(getattr(frames, "dropped", 0))
                    batch_bytes = pcm_payload_bytes(batch)
                    buffered_bytes = getattr(frames, "buffered_bytes", 0)
                    client.headers["X-Backlog-Bytes"] = str(
                        max(0, buffered_bytes - batch_bytes)
                    )
                    events = client.audio(batch)
                    acknowledge = getattr(frames, "acknowledge", None)
                    if acknowledge is not None:
                        acknowledge(batch_bytes)
                    store_events(output, events)
            stage = "stop"
        finally:
            result = client.stop()
            frames.endpoint_exit = result["exit"]
            if result["exit"] != 0:
                frames.failure = "worker"
            with captions.open("a") as output:
                store_events(output, result["events"])
            if owns_link():
                if result.get("delivery"):
                    write_private(delivery, result["delivery"])
                if result.get("context"):
                    write_private(
                        directory.parent / ".last-context.json", result["context"]
                    )
            print("endpoint exit", result["exit"], file=sys.stderr, flush=True)
    except (
        OSError,
        ValueError,
        KeyError,
        http.client.HTTPException,
        Unavailable,
    ) as exc:
        frames.failure = stage
        # Never log server response text, connection details or local paths.
        print(
            "HTTPS captions unavailable:",
            stage,
            type(exc).__name__,
            file=sys.stderr,
            flush=True,
        )
    finally:
        if client is not None:
            frames.retries = int(client.headers.get("X-Retries", 0))
        if owns_link():
            link.unlink(missing_ok=True)


def main(directory):
    os.umask(0o077)
    frames = FrameBuffer()
    print("monitor sources", file=sys.stderr, flush=True)
    thread = threading.Thread(target=transmit, args=(frames, directory), daemon=True)
    thread.start()
    ready_sources = set()
    overflow = False
    dropped = 0
    bad_input = None
    try:
        for packet in packets(sys.stdin.buffer):
            if overflow:
                dropped += 1
                frames.dropped = dropped
                continue
            try:
                queued = frames.put(packet)
                if queued:
                    source = packet[0]
                    if source not in ready_sources:
                        print(f"source {source} ready", file=sys.stderr, flush=True)
                        ready_sources.add(source)
            except BufferError:
                overflow = True
                dropped += 1
                frames.dropped = dropped
                print(
                    "relay PCM buffer reached its 120-second capacity",
                    file=sys.stderr,
                    flush=True,
                )
                # Keep consuming the recorder pipe so its audio callback cannot
                # block. The capture remains intact in original.mp4; captions
                # fail explicitly after the bounded relay buffer drains.
    except (ValueError, OSError, audioop.error) as exc:
        bad_input = exc
    finally:
        frames.close()
    print("dropped", dropped, file=sys.stderr, flush=True)
    thread.join(DRAIN_SECONDS)
    if thread.is_alive():
        frames.failure = "drain"
        print("relay transmission exceeded its drain deadline", file=sys.stderr)
    if overflow:
        frames.failure = "overflow"
    if bad_input:
        frames.failure = "input"
    print("relay summary", json.dumps(frames.summary()), file=sys.stderr, flush=True)
    if (directory / "original.mp4").exists():

        def mark(phase, size=0):
            try:
                receipt = json.loads((directory.parent / ".delivery.json").read_text())
                if receipt["session"] == directory.name:
                    reporter = Client(receipt["key"])
                    try:
                        reporter.report("encode", phase, size)
                    finally:
                        reporter.http.close()
            except (
                KeyError,
                ValueError,
                OSError,
                Unavailable,
                http.client.HTTPException,
            ):
                print("Encoding indicator unavailable", file=sys.stderr)

        mark("busy")
        try:
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("compress.py")),
                    str(directory),
                ],
                check=True,
            )
        except subprocess.SubprocessError:
            mark("error")
            raise
        mark(
            "done", (directory / ("Roleplay-" + directory.name + ".mp4")).stat().st_size
        )
    if bad_input:
        raise bad_input
    if overflow:
        raise SystemExit("Audio relay stopped at its finite PCM buffer limit.")
    if frames.failure:
        raise SystemExit(f"Audio relay failed during {frames.failure}.")
    if frames.buffered_bytes:
        raise SystemExit(
            f"Audio relay left {frames.buffered_bytes} unacknowledged PCM bytes."
        )


if __name__ == "__main__":
    with relay_activity():
        main(Path(sys.argv[1]))
