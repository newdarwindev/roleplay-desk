"""Deterministic slow-link integration for the PCM relay and audio client."""

import io
import json
import os
import struct
import tempfile
import threading
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from scripts import relay
from scripts.client import MAX_PCM_AUDIO, MAX_WIRE_AUDIO, Client
from scripts.relay import FrameBuffer, packets, transmit


def pcm_frames(count):
    """Alternate 20 ms mono frames for 100 frames per stereo second."""
    source = bytearray()
    for number in range(count):
        channel = number % 2
        sample = (number * 37 + channel * 7000) % 30000 - 15000
        pcm = struct.pack("<h", sample) * 320
        source.extend(struct.pack("<4I", channel, 16000, 2, len(pcm)))
        source.extend(pcm)
    return list(packets(io.BytesIO(source)))


class FakeResponse:
    status = 200

    def __init__(self, value):
        self.value = json.dumps(value).encode()

    def read(self):
        return self.value


class FakeSocket:
    def __init__(self):
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout


class StalledHTTP:
    """Local controller stand-in; gate the first two audio responses."""

    def __init__(self):
        self.timeout = 8
        self.sock = FakeSocket()
        self.entered = [threading.Event(), threading.Event()]
        self.release = [threading.Event(), threading.Event()]
        self.calls = []
        self.raw_batches = []
        self.wire_batches = []
        self.closed = False
        self.audio_calls = 0
        self.cursor = 0

    def request(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        self.calls.append((method, path, body, headers))
        if path == "/v1/sessions":
            reply = {"key": "synthetic-key", "audio_deflate": True}
        elif path == "/v1/audio":
            call = self.audio_calls
            self.audio_calls += 1
            if call < len(self.entered):
                self.entered[call].set()
                if not self.release[call].wait(2):
                    raise AssertionError(
                        "test did not release the stalled audio request"
                    )
            encoded = headers.get("Content-Encoding") == "deflate"
            raw = zlib.decompress(body) if encoded else body
            self.wire_batches.append((body, headers, raw))
            self.raw_batches.append(raw)
            self.cursor += len(raw)
            reply = {"next": self.audio_calls, "cursor": self.cursor, "events": []}
        elif path == "/v1/stop":
            reply = {"exit": 0, "events": []}
        else:
            raise AssertionError(f"unexpected local HTTP route: {path}")
        self.response = FakeResponse(reply)

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def local_client(http):
    """Construct the real Client with a fake HTTP transport and no TLS/network."""
    client = Client.__new__(Client)
    client.http = http
    client.key = ""
    client.number = 0
    client.cursor = 0
    client.headers = {"X-Retries": "0"}
    client.audio_deflate = False
    return client


def count_frames(batch):
    count = 0
    cursor = 0
    while cursor < len(batch):
        if cursor + 5 > len(batch):
            raise AssertionError("truncated frame header")
        size = struct.unpack("<I", batch[cursor + 1 : cursor + 5])[0]
        cursor += 5 + size
        if cursor > len(batch):
            raise AssertionError("truncated PCM payload")
        count += 1
    return count


class BacklogTests(unittest.TestCase):
    def test_missing_acknowledgement_fails_even_below_capacity(self):
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(relay, "packets", return_value=iter(pcm_frames(1))),
            patch.object(relay, "transmit"),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(SystemExit, "640 unacknowledged"),
        ):
            relay.main(Path(tmp))

    def test_overflow_drains_recorder_exports_capture_and_reports_failure(self):
        frames = pcm_frames(7)
        queue = FrameBuffer(max_bytes=2 * 640)
        source = iter(frames)
        log = io.StringIO()
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        with tempfile.TemporaryDirectory() as tmp:
            take = Path(tmp) / "synthetic-overflow"
            take.mkdir()
            original = take / "original.mp4"
            original.write_bytes(b"synthetic recording")
            video = take / f"Roleplay-{take.name}.mp4"
            with (
                patch.object(relay, "FrameBuffer", return_value=queue),
                patch.object(relay, "packets", return_value=source),
                patch.object(relay, "transmit"),
                patch.object(
                    relay.subprocess, "run", side_effect=lambda *a, **kw: video.touch()
                ) as encode,
                redirect_stderr(log),
                self.assertRaisesRegex(SystemExit, "buffer limit"),
            ):
                relay.main(take)
            self.assertIsNone(next(source, None))
            self.assertIn("dropped 5", log.getvalue().splitlines())
            self.assertEqual(queue.get(timeout=0), frames[0])
            self.assertEqual(queue.get(timeout=0), frames[1])
            self.assertIsNone(queue.get(timeout=0))
            self.assertEqual(original.read_bytes(), b"synthetic recording")
            encode.assert_called_once()
            self.assertEqual(encode.call_args.args[0][-1], str(take))
            self.assertTrue(video.exists())

    def test_five_second_stall_drains_lossless_backlog_then_stops(self):
        # A burst fills the first batch. Capture one, then 5.01 seconds
        # more while the corresponding HTTP responses are outstanding.
        frames = pcm_frames(1501)
        self.assertTrue(all(len(frame) == 645 for frame in frames))
        buffer = FrameBuffer(max_bytes=1_100_000)
        for frame in frames[:900]:
            buffer.put(frame)
        http = StalledHTTP()
        client = local_client(http)
        with tempfile.TemporaryDirectory() as temp:
            take = Path(temp) / "synthetic-backlog"
            take.mkdir()
            with (
                patch("scripts.relay.Client", return_value=client),
                patch("scripts.relay.recorder_load", return_value={}),
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                task = pool.submit(transmit, buffer, take)
                try:
                    self.assertTrue(http.entered[0].wait(1))
                    self.assertTrue(client.audio_deflate)
                    for frame in frames[900:1000]:
                        buffer.put(frame)
                    # Include all in-flight PCM until the acknowledgement arrives.
                    self.assertEqual(buffer.buffered_bytes, 1000 * 640)
                    http.release[0].set()
                    self.assertTrue(http.entered[1].wait(1))
                    first = count_frames(http.raw_batches[0])
                    self.assertGreater(first, 700)
                    for frame in frames[1000:]:
                        buffer.put(frame)
                    self.assertEqual(buffer.buffered_bytes, (1501 - first) * 640)
                finally:
                    buffer.close()
                    for gate in http.release:
                        gate.set()
                task.result(timeout=3)
            self.assertFalse((take.parent / ".connection.json").exists())

        self.assertEqual(len(http.wire_batches), 3)
        waiting = [
            int(headers["X-Backlog-Bytes"]) for _, headers, _ in http.wire_batches
        ]
        self.assertEqual(waiting, [(900 - first) * 640, 0, 0])
        self.assertEqual(buffer.buffered_bytes, 0)
        self.assertIsNone(buffer.get(timeout=0))
        with self.assertRaises(RuntimeError):
            buffer.put(frames[-1])

        decoded = b"".join(http.raw_batches)
        self.assertEqual(decoded, b"".join(frames))
        self.assertEqual(
            sum(count_frames(batch) for batch in http.raw_batches), len(frames)
        )
        self.assertEqual(client.number, len(http.raw_batches))
        self.assertEqual(client.cursor, len(decoded))
        self.assertEqual({frame[0] for frame in frames}, {0, 1})
        for wire, headers, raw in http.wire_batches:
            self.assertLessEqual(len(wire), MAX_WIRE_AUDIO)
            self.assertLessEqual(len(raw), MAX_PCM_AUDIO)
            self.assertEqual(headers.get("Content-Encoding"), "deflate")
            self.assertEqual(zlib.decompress(wire), raw)

        self.assertFalse(client.audio_deflate)
        self.assertTrue(http.closed)
        self.assertEqual(http.sock.timeout, 24)
        self.assertEqual(http.calls[-1][1], "/v1/stop")


if __name__ == "__main__":
    unittest.main()
