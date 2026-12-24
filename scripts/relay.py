"""macOS audio relay. Keep the recorder independent of network latency."""

import array
import audioop
import queue
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path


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
            raw, 2, 1, rate, 16000, 1, 1, states.get(source)
        )
        yield struct.pack("<BI", source, len(pcm)) + pcm


def transmit(frames, directory):
    args = [
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oConnectTimeout=4",
        "-oServerAliveInterval=2",
        "-oServerAliveCountMax=2",
        "strix",
        "cd ~/roleplay-desk && exec ~/.roleplay-venv/bin/python -u endpoint.py "
        + directory.name,
    ]
    pending = None
    with (directory / "captions.jsonl").open("ab", buffering=0) as output:
        while True:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=output)
            try:
                while True:
                    if pending is None:
                        pending = frames.get()
                    if pending is None:
                        proc.stdin.close()
                        proc.wait(timeout=20)
                        print(
                            "endpoint exit",
                            proc.returncode,
                            flush=True,
                            file=sys.stderr,
                        )
                        return
                    proc.stdin.write(pending)
                    proc.stdin.flush()
                    pending = None
            except BrokenPipeError:
                print("reconnecting", flush=True, file=sys.stderr)
                time.sleep(0.5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()


def main(directory):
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
