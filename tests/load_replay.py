"""Accelerate synthetic two-channel sessions. --live also exercises idle Strix."""

import argparse
import audioop
import hashlib
import json
import secrets
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from release_resources import APP

from scripts import relay
from scripts.client import MAX_PCM_AUDIO, MAX_WIRE_AUDIO, Client
from scripts.questions import BANK, question, similarity

TICKS = 50  # two 20 ms packets per tick
SIZE = 640  # 16 kHz mono, signed 16-bit samples
ITEMS = (BANK[0], BANK[14])


def samples(item):
    data = subprocess.check_output(
        [
            "/opt/homebrew/bin/ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(APP / "mock/audio/short" / (item["id"] + ".mp3")),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "-",
        ]
    )
    assert 0 < len(data) < 6 * SIZE * TICKS
    return [data[i : i + SIZE].ljust(SIZE, b"\0") for i in range(0, len(data), SIZE)]


def frames(tracks, tick, *, dense=False):
    for channel, track in enumerate(tracks):
        position = (tick - (400 if channel else 50)) % (len(track) if dense else 700)
        pcm = track[position] if position < len(track) else bytes(SIZE)
        yield struct.pack("<BI", channel, SIZE) + pcm


class AcceleratedBuffer(relay.FrameBuffer):
    def get(self, timeout=None):
        # Simulated round trips control the queue instead of a wall clock.
        return super().get(timeout=0)


def simulate(tracks, label, delays, *, dense=False, compressed=True, initial=0):
    pending = AcceleratedBuffer()
    batches = relay.batches(pending, audio_deflate=compressed)
    original, received = hashlib.sha256(), hashlib.sha256()
    next_send = initial
    sent = count = 0

    def accept(batch):
        nonlocal sent, count
        assert batch and len(batch) <= MAX_PCM_AUDIO
        packed = zlib.compress(batch, 1) if compressed else batch
        if len(packed) < len(batch):
            wire, decoded = packed, zlib.decompress(packed)
        else:
            wire = decoded = batch
        assert len(wire) <= MAX_WIRE_AUDIO
        received.update(decoded)
        sent += len(wire)
        count += 1
        pending.acknowledge(relay.pcm_payload_bytes(decoded))

    for tick in range(15 * 60 * TICKS):
        for packet in frames(tracks, tick, dense=dense):
            original.update(packet)
            pending.put(packet)
        if tick >= next_send:
            next_send += delays[count % len(delays)]
            accept(next(batches))
    pending.close()
    for batch in batches:
        accept(batch)
    assert original.digest() == received.digest()
    assert pending.buffered_bytes == 0
    assert pending.source_bytes == [15 * 60 * 32000] * 2
    print(
        f"{label}: 15 min, 90,000 frames matched byte for byte, "
        f"{count} batches, {sent} wire bytes, peak {pending.peak_bytes} PCM bytes",
        flush=True,
    )


def burst(tracks):
    """Deliver a 42-second backlog to the real service and verify all six turns."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / ("questions-backlog-" + secrets.token_hex(8))
        folder.mkdir(mode=0o700)
        pending = relay.FrameBuffer()
        for tick in range(42 * TICKS):
            for packet in frames(tracks, tick):
                pending.put(packet)
        pending.close()
        assert pending.buffered_bytes == 42 * 64000
        assert Client().request("health")["busy"] is False, "Desk already in use"
        relay.transmit(pending, folder)
        assert not pending.failure and pending.endpoint_exit == 0
        assert (
            not pending.buffered_bytes
            and not (folder.parent / ".connection.json").exists()
        )
        rows = [
            json.loads(line)
            for line in (folder / "captions.jsonl").read_text().splitlines()
        ]
        turns = [row for row in rows if row["role"] in ("INTERVIEWER", "YOU")]
        assert rows[-1]["text"] == "Session ended"
        assert [t["source"] for t in turns] == [0, 1] * 3
        for turn in turns:
            channel = turn["source"]
            assert turn["role"] == ("YOU" if channel else "INTERVIEWER")
            assert similarity(turn["text"], ITEMS[channel]["question"]) >= 0.78
        context = json.loads((folder.parent / ".last-context.json").read_text())
        assert context["session"] == folder.name
        net = context["network"]
        assert net["pcm_size"] == 42 * TICKS * 2 * (SIZE + 5)
        assert 0 < net["size"] < net["pcm_size"]
        assert net["backlog"] == net["dropped"] == net["queue"] == 0
        assert not Client().request("health")["busy"]
        print(
            f"Strix HTTPS: {len(turns)} turns, {net['packets']} batches, no drops or backlog, idle"
        )


def final_on_close(tracks):
    """End the microphone-channel fixture in speech, without a trailing pause."""
    client = Client()
    rows = []

    def send(channel, pcm):
        for offset in range(0, len(pcm), 16000):
            part = pcm[offset : offset + 16000]
            rows.extend(client.audio(struct.pack("<BI", channel, len(part)) + part))

    def wait_for(predicate):
        deadline = time.monotonic() + 20
        while not predicate():
            assert time.monotonic() < deadline, "Pending speech event"
            rows.extend(client.audio(b""))
            time.sleep(0.06)

    # Use different bundled questions, never a participant's expected reply.
    last = b"".join(tracks[1])
    while len(last) > 320 and audioop.rms(last[-320:], 2) < 100:
        last = last[:-320]
    assert not client.request("health")["busy"], "Desk already in use"
    client.start("qa-flush-" + secrets.token_hex(8))
    try:
        wait_for(lambda: any(e["text"].startswith("Listening") for e in rows))
        send(0, b"".join(tracks[0]) + bytes(48000))
        wait_for(lambda: question(rows, ITEMS[0]))
        send(1, last)
        assert not any(e.get("source") == 1 for e in rows)
    finally:
        result = client.stop()
    events = result["events"]
    assert result["exit"] == 0 and events[-1]["text"] == "Session ended"
    mic = [e["text"] for e in events if e["role"] == "YOU" and e.get("source") == 1]
    score = similarity(" ".join(mic), ITEMS[1]["question"])
    assert score >= 0.78 and not Client().request("health")["busy"]
    print(
        f"Strix HTTPS: last microphone-channel turn arrived on stop ({score:.1%}), idle"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="also replay a burst and a final segment on an idle, private Strix",
    )
    args = parser.parse_args()
    tracks = [samples(item) for item in ITEMS]
    simulate(tracks, "Jitter", [48, 65, 254, 79, 118, 245, 39])
    simulate(
        tracks,
        "Continuous overlapping speech",
        [15, 22, 12, 64, 254, 32, 53, 79, 118, 245, 39],
        dense=True,
    )
    simulate(tracks, "Near capacity", [4], initial=115 * TICKS)
    simulate(tracks, "Legacy uncompressed", [80], dense=True, compressed=False)
    if args.live:
        burst(tracks)
        final_on_close(tracks)
