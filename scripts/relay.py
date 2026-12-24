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
from pathlib import Path

if __package__:
    from .client import Client, Unavailable, write_private
else:
    from client import Client, Unavailable, write_private


def packets(stream):
    states = {}
    while True:
        header = stream.read(16)
        if len(header) != 16:
            return
        source, rate, size, length = struct.unpack("<4I", header)
        if source > 1 or size not in (2, 4) or length > 1048576 or not rate:
            raise ValueError("Invalid PCM header")
        raw = stream.read(length)
        if len(raw) != length:
            return
        if size == 4:
            raw = array.array(
                "h", (int(max(-1, min(1, x)) * 32767) for x in array.array("f", raw))
            ).tobytes()
        pcm, states[source] = audioop.ratecv(
            raw, 2, 1, rate, 16000, states.get(source), 1, 1
        )
        yield struct.pack("<BI", source, len(pcm)) + pcm


def batches(frames):
    # Frame both channels in bounded, ordered HTTP requests. Empty requests
    # collect pending captions and keep a silent capture alive.
    while True:
        batch = bytearray()
        deadline = time.monotonic() + 0.08
        while len(batch) < 60000:
            try:
                frame = frames.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if frame is None:
                if batch:
                    yield bytes(batch)
                return
            batch.extend(frame)
            if time.monotonic() >= deadline:
                break
        yield bytes(batch)


def store_events(output, events):
    for event in events:
        print(json.dumps(event), file=output, flush=True)


def recorder_load():
    """Sample the recorder and its relay. No process names, arguments or paths are sent."""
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
    client = None
    try:
        client = Client()
        state = client.start(directory.name)
        write_private(link, state)
        delivery = directory.parent / ".delivery.json"
        delivery.unlink(missing_ok=True)
        measured = 0
        print("transport https", file=sys.stderr, flush=True)
        with (directory / "captions.jsonl").open("a") as output:
            try:
                for batch in batches(frames):
                    if sys.platform == "darwin" and time.monotonic() - measured >= 1:
                        client.headers.update(recorder_load())
                        measured = time.monotonic()
                    client.headers["X-Dropped"] = str(getattr(frames, "dropped", 0))
                    store_events(output, client.audio(batch))
            finally:
                result = client.stop()
                store_events(output, result["events"])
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
        print("HTTPS captions unavailable:", exc, file=sys.stderr, flush=True)
    finally:
        if link.exists() and json.loads(link.read_text())["session"] == directory.name:
            link.unlink()


def main(directory):
    os.umask(0o077)
    frames = queue.Queue(maxsize=6000)
    thread = threading.Thread(target=transmit, args=(frames, directory), daemon=True)
    thread.start()
    dropped = 0
    for packet in packets(sys.stdin.buffer):
        if frames.full():
            frames.get_nowait()
            dropped += 1
            frames.dropped = dropped
        frames.put_nowait(packet)
    print("dropped", dropped, file=sys.stderr)
    if frames.full():
        frames.get_nowait()
    frames.put_nowait(None)
    thread.join(25)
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


if __name__ == "__main__":
    main(Path(sys.argv[1]))
