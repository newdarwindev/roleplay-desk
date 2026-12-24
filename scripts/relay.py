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


def transmit(frames, directory):
    link = directory.parent / ".connection.json"
    client = None
    try:
        client = Client()
        state = client.start(directory.name)
        write_private(link, state)
        print("transport https", file=sys.stderr, flush=True)
        with (directory / "captions.jsonl").open("a") as output:
            try:
                for batch in batches(frames):
                    store_events(output, client.audio(batch))
            finally:
                result = client.stop()
                store_events(output, result["events"])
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
        frames.put_nowait(packet)
    print("dropped", dropped, file=sys.stderr)
    if frames.full():
        frames.get_nowait()
    frames.put_nowait(None)
    thread.join(25)
    if (directory / "original.mp4").exists():
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("compress.py")),
                str(directory),
            ],
            check=True,
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
