"""Pace two audio channels for a full session without capturing or granting a pass."""

import argparse
import json
import secrets
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from release_resources import APP

from scripts.client import Client
from scripts.questions import BANK, response, similarity

# Use two different, already recorded prompts. Neither is a mock candidate answer.
FORMATS = [(48000, 4, "f32le"), (44100, 2, "s16le")]


def sample(item, source):
    rate, _, encoding = FORMATS[source]
    return subprocess.check_output(
        [
            "/opt/homebrew/bin/ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(APP / "mock/audio/short" / (item["id"] + ".mp3")),
            "-ar",
            str(rate),
            "-ac",
            "1",
            "-f",
            encoding,
            "-",
        ]
    )


def stream(directory, relay, minutes):
    trace = directory / "captions.jsonl"
    link = directory.parent / ".connection.json"
    observer = None
    answered = set()
    observed = []
    widths = [rate * size // 50 for rate, size, _ in FORMATS]
    headers = [
        struct.pack("<4I", i, rate, size, widths[i])
        for i, (rate, size, _) in enumerate(FORMATS)
    ]
    samples = [sample(BANK[0], 0), sample(BANK[14], 1)]
    started = time.monotonic()
    last = 0
    for tick in range(50 * 60 * minutes):
        for i, width in enumerate(widths):
            offset = (tick % 3000 - (200 if i == 0 else 1500)) * width
            data = samples[i][offset : offset + width] if offset >= 0 else b""
            relay.stdin.write(headers[i] + data.ljust(width, b"\x00"))
        relay.stdin.flush()
        if tick % 25 == 0:
            if not observer and link.is_file():
                state = json.loads(link.read_text())
                assert state["session"] == directory.name
                observer = Client(state["key"])
            if tick > 500:
                assert link.is_file() and relay.poll() is None
            if trace.is_file():
                with trace.open() as f:
                    f.seek(last)
                    for line in f:
                        if not line.endswith("\n"):
                            break
                        row = json.loads(line)
                        last += len(line.encode())
                        if row["role"] not in ("YOU", "INTERVIEWER"):
                            continue
                        channel = len(observed) % 2
                        expected = BANK[14 if channel else 0]
                        assert row["source"] == channel, row
                        assert row["role"] == ("YOU" if channel else "INTERVIEWER")
                        assert similarity(row["text"], expected["question"]) >= 0.78, (
                            row
                        )
                        observed.append(row["ms"])
                        if not channel:
                            key = str(row["at"])
                            observer.answer(key, response(expected), "ready", "mock")
                            answered.add(key)
                        print(
                            f"{tick / 50:6.1f}s   channel {channel}   {row['ms']} ms",
                            flush=True,
                        )
        time.sleep(max(0, started + (tick + 1) / 50 - time.monotonic()))
    assert len(observed) == 2 * minutes and len(answered) == minutes
    print(
        f"{minutes} min · {len(observed)} speech turns · {len(answered)} examples · "
        f"median decode {statistics.median(observed):g} ms · max decode {max(observed)} ms"
    )


def main(minutes):
    assert (APP / "scripts/relay.py").is_file()
    assert not Client().request("health")["busy"], "The desk is already in use"
    with tempfile.TemporaryDirectory() as root:
        session = Path(root) / ("questions-endurance-" + secrets.token_hex(8))
        session.mkdir()
        log = session / "relay.log"
        with log.open("w") as output:
            relay = subprocess.Popen(
                [sys.executable, "-B", str(APP / "scripts/relay.py"), str(session)],
                stdin=subprocess.PIPE,
                stderr=output,
            )
            try:
                stream(session, relay, minutes)
            finally:
                relay.stdin.close()
                relay.wait(timeout=70)
                report = log.read_text()
                print(report, flush=True)
        for line in (
            "dropped 0",
            "transport https",
            "endpoint exit 0",
            "source 0 ready",
            "source 1 ready",
        ):
            assert report.splitlines().count(line) == 1, report
        assert relay.returncode == 0 and not (Path(root) / ".connection.json").exists()
        context = json.loads((Path(root) / ".last-context.json").read_text())
        assert (
            context["session"] == session.name and context["status"] == "Session ended"
        )
        net = context["network"]
        counters = {
            key: net[key]
            for key in (
                "packets",
                "pcm_size",
                "size",
                "backlog",
                "dropped",
                "queue",
                "retries",
            )
        }
        print("Final relay counters", json.dumps(counters), flush=True)
        assert net["pcm_size"] == minutes * 60 * 50 * 2 * 645
        assert net["backlog"] == net["dropped"] == net["queue"] == 0
        assert 0 < net["size"] < net["pcm_size"]
        summary = next(
            json.loads(line.removeprefix("relay summary "))
            for line in report.splitlines()
            if line.startswith("relay summary ")
        )
        assert summary["source_bytes"] == [minutes * 60 * 32000] * 2
        assert summary["unacknowledged_bytes"] == 0 and not summary["failure"]
        assert not Client().request("health")["busy"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=15, choices=range(1, 61))
    main(parser.parse_args().minutes)
