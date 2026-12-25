import contextlib
import io
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.client import MAX_PCM_AUDIO, MAX_WIRE_AUDIO, Unavailable
from scripts.relay import (
    BUFFER_PCM_BYTES,
    FrameBuffer,
    batches,
    main,
    packets,
    pcm_payload_bytes,
    relay_activity,
)


def frame(channel, pcm):
    return struct.pack("<BI", channel, len(pcm)) + pcm


def unpack_batch(batch):
    result = []
    offset = 0
    while offset < len(batch):
        channel, length = struct.unpack("<BI", batch[offset : offset + 5])
        offset += 5
        payload = batch[offset : offset + length]
        if len(payload) != length:
            raise AssertionError("partial frame in batch")
        result.append((channel, payload))
        offset += length
    return result


class Relay(unittest.TestCase):
    def test_idle_sleep_guard_releases_on_error_and_never_reads_pcm(self):
        with (
            patch("scripts.relay.sys.platform", "darwin"),
            patch("scripts.relay.subprocess.Popen") as launch,
            self.assertRaisesRegex(ValueError, "bad stream"),
            relay_activity() as guard,
        ):
            launch.assert_called_once_with(
                ["/usr/bin/caffeinate", "-is", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            guard.terminate.assert_not_called()
            guard.wait.side_effect = [subprocess.TimeoutExpired("caffeinate", 2), 0]
            raise ValueError("bad stream")
        guard.terminate.assert_called_once_with()
        guard.kill.assert_called_once_with()
        self.assertEqual(guard.wait.call_count, 2)

    def test_no_sleep_helper_still_allows_recording(self):
        output = io.StringIO()
        with (
            patch("scripts.relay.sys.platform", "darwin"),
            patch("scripts.relay.subprocess.Popen", side_effect=OSError("private")),
            contextlib.redirect_stderr(output),
            relay_activity() as guard,
        ):
            self.assertIsNone(guard)
        self.assertEqual(output.getvalue(), "Idle sleep protection unavailable\n")
        with (
            patch("scripts.relay.sys.platform", "linux"),
            patch("scripts.relay.subprocess.Popen") as launch,
            relay_activity() as guard,
        ):
            self.assertIsNone(guard)
            launch.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "macOS power assertions")
    def test_real_idle_sleep_assertion_exists_only_for_the_relay(self):
        with relay_activity() as guard:
            self.assertIsNotNone(guard)
            prefix = f"pid {guard.pid}(caffeinate):"
            deadline = time.monotonic() + 3
            while True:
                lines = subprocess.check_output(
                    ["/usr/bin/pmset", "-g", "assertions"], text=True, timeout=3
                ).splitlines()
                ours = [s for s in lines if prefix in s]
                if any("PreventUserIdleSystemSleep" in s for s in ours):
                    break
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.assertFalse(any("PreventUserIdleDisplaySleep" in s for s in ours))
        self.assertIsNotNone(guard.poll())
        remaining = subprocess.check_output(
            ["/usr/bin/pmset", "-g", "assertions"], text=True, timeout=3
        )
        self.assertFalse(prefix in remaining, "Relay power assertion was not released")

    def test_two_devices(self):
        source = bytearray()
        for _ in range(10):
            for ch, rate, size, fmt, sample in [
                (0, 48000, 4, "f", 0.25),
                (1, 44100, 2, "h", -2000),
            ]:
                count = rate // 100
                source += struct.pack("<4I", ch, rate, size, count * size)
                source += struct.pack("<" + fmt, sample) * count
        result = list(packets(io.BytesIO(source)))
        self.assertEqual(len(result), 20)
        for i, frame in enumerate(result):
            channel, length = struct.unpack("<BI", frame[:5])
            self.assertEqual(channel, i % 2)
            self.assertEqual(length, len(frame) - 5)
            self.assertEqual(length, 320)
            self.assertAlmostEqual(
                struct.unpack("<h", frame[-2:])[0], -2000 if channel else 8191, delta=1
            )

    def test_missing_pcm(self):
        for data in (b"partial", struct.pack("<4I", 0, 48000, 4, 8) + bytes(4)):
            with self.assertRaisesRegex(ValueError, "Truncated"):
                list(packets(io.BytesIO(data)))
        self.assertEqual(list(packets(io.BytesIO(b""))), [])

    def test_failed_stop_is_not_a_success_even_when_every_frame_was_accepted(self):
        # Previously an empty backlog and "dropped 0" masked a failed shutdown.
        fake = Mock(audio_deflate=False, headers={"X-Retries": "2"})
        fake.start.return_value = {"session": "fixture", "key": "private"}
        fake.audio.return_value = []
        fake.stop.side_effect = Unavailable("sensitive error details")
        source = struct.pack("<4I", 1, 16000, 2, 4) + b"abcd"
        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("scripts.relay.os.umask"),
            patch("scripts.relay.Client", return_value=fake),
            patch("scripts.relay.recorder_load", return_value={}),
            patch(
                "scripts.relay.sys.stdin", SimpleNamespace(buffer=io.BytesIO(source))
            ),
            contextlib.redirect_stderr(output),
        ):
            take = Path(tmp) / "fixture"
            take.mkdir()
            with self.assertRaisesRegex(SystemExit, "stop"):
                main(take)
            self.assertFalse((take.parent / ".connection.json").exists())
        log = output.getvalue()
        self.assertNotIn("sensitive", log)
        self.assertNotIn("private", log)
        summary = self.summary(log)
        self.assertEqual(summary["failure"], "stop")
        self.assertEqual(summary["retries"], 2)
        self.assertEqual(summary["unacknowledged_bytes"], 0)
        self.assertEqual(summary["source_bytes"], [0, 4])

    def summary(self, log):
        lines = [row for row in log.splitlines() if row.startswith("relay summary ")]
        self.assertEqual(len(lines), 1)
        return json.loads(lines[0].removeprefix("relay summary "))

    def test_source_readiness_reports_only_first_queued_nonempty_frame(self):
        source = b"".join(
            [
                struct.pack("<4I", 1, 16000, 2, 0),
                struct.pack("<4I", 0, 16000, 2, 4) + bytes([1, 0]) * 2,
                struct.pack("<4I", 0, 16000, 2, 4) + bytes([2, 0]) * 2,
                struct.pack("<4I", 1, 16000, 2, 4) + bytes([3, 0]) * 2,
            ]
        )

        def consume(frames, _directory):
            while True:
                queued = frames.get(timeout=0.1)
                if queued is None:
                    return
                frames.acknowledge(len(queued) - 5)

        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.relay.os.umask"),
            patch("scripts.relay.transmit", consume),
            patch(
                "scripts.relay.sys.stdin",
                SimpleNamespace(buffer=io.BytesIO(source)),
            ),
            contextlib.redirect_stderr(output),
        ):
            main(Path(directory))

        self.assertEqual(
            output.getvalue().splitlines()[:4],
            ["monitor sources", "source 0 ready", "source 1 ready", "dropped 0"],
        )
        summary = self.summary(output.getvalue())
        self.assertEqual(summary["source_bytes"], [8, 4])
        self.assertGreaterEqual(summary["peak_bytes"], 4)
        self.assertEqual(summary["unacknowledged_bytes"], 0)

    def test_rejected_packet_does_not_report_source_ready(self):
        source = struct.pack("<4I", 2, 16000, 2, 2) + bytes([0, 0])

        def consume(frames, _directory):
            while frames.get(timeout=0.1) is not None:
                pass

        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.relay.os.umask"),
            patch("scripts.relay.transmit", consume),
            patch(
                "scripts.relay.sys.stdin",
                SimpleNamespace(buffer=io.BytesIO(source)),
            ),
            contextlib.redirect_stderr(output),
            self.assertRaises(ValueError),
        ):
            main(Path(directory))

        self.assertNotIn("source 0 ready", output.getvalue())
        self.assertNotIn("source 1 ready", output.getvalue())
        self.assertEqual(self.summary(output.getvalue())["failure"], "input")

    def test_reject_bad_input(self):
        for data in [
            (2, 48000, 2, 0),
            (1, 0, 2, 0),
            (0, 16000, 3, 0),
            (0, 16000, 4, 2000000),
        ]:
            with self.assertRaises(ValueError):
                list(packets(io.BytesIO(struct.pack("<4I", *data))))

    def test_frame_buffer_is_byte_capped_and_close_drains_without_dropping(self):
        frames = FrameBuffer(max_bytes=128)
        first = frame(0, b"a" * 64)
        second = frame(1, b"b" * 64)
        frames.put(first)
        frames.put(second)
        self.assertEqual(frames.buffered_bytes, 128)
        with self.assertRaises(BufferError):
            frames.put(frame(0, b"c" * 2))
        self.assertEqual(frames.get(timeout=0), first)
        self.assertEqual(frames.buffered_bytes, 128)
        frames.acknowledge(64)
        self.assertEqual(frames.buffered_bytes, 64)
        frames.put(frame(0, b"c" * 64))
        frames.close()
        outgoing = list(batches(frames))
        self.assertEqual(outgoing, [second + frame(0, b"c" * 64)])
        frames.acknowledge(pcm_payload_bytes(outgoing[0]))
        self.assertEqual(frames.buffered_bytes, 0)
        self.assertIsNone(frames.get(timeout=0))

    def test_default_buffer_holds_at_least_120_seconds_of_stereo_pcm(self):
        self.assertEqual(BUFFER_PCM_BYTES, 120 * 2 * 16000 * 2)
        self.assertGreaterEqual(BUFFER_PCM_BYTES, 120 * 2 * 16000 * 2)

    def test_close_wakes_a_waiting_reader(self):
        frames = FrameBuffer(max_bytes=64)
        received = []
        reader = threading.Thread(target=lambda: received.append(frames.get()))
        reader.start()
        time.sleep(0.01)
        frames.close()
        reader.join(1)
        self.assertFalse(reader.is_alive())
        self.assertEqual(received, [None])

    def test_legacy_batches_preserve_frame_order_and_limits(self):
        frames = FrameBuffer(max_bytes=1024 * 1024)
        expected = []
        for index in range(20):
            payload = struct.pack("<h", index) * 12000
            item = frame(index % 2, payload)
            expected.append((index % 2, payload))
            frames.put(item)
        frames.close()
        sent = []
        for batch in batches(frames):
            self.assertLessEqual(len(batch), MAX_WIRE_AUDIO)
            decoded = unpack_batch(batch)
            self.assertTrue(all(len(pcm) <= 65536 for _, pcm in decoded))
            sent.extend(decoded)
            frames.acknowledge(pcm_payload_bytes(batch))
        self.assertEqual(sent, expected)

    def test_negotiated_batches_use_compression_to_catch_up(self):
        frames = FrameBuffer(max_bytes=BUFFER_PCM_BYTES)
        expected = []
        payload = b"\0\0" * 32768
        for index in range(16):
            channel = index % 2
            frames.put(frame(channel, payload))
            expected.append((channel, payload))
        frames.close()
        sent = []
        batches_out = list(batches(frames, audio_deflate=True))
        self.assertTrue(batches_out)
        self.assertTrue(any(len(batch) > MAX_WIRE_AUDIO for batch in batches_out))
        for batch in batches_out:
            self.assertLessEqual(len(batch), MAX_PCM_AUDIO)
            self.assertLessEqual(len(zlib.compress(batch, 1)), MAX_WIRE_AUDIO)
            decoded = unpack_batch(batch)
            self.assertTrue(all(len(pcm) <= 65536 for _, pcm in decoded))
            sent.extend(decoded)
            frames.acknowledge(pcm_payload_bytes(batch))
        self.assertEqual(sent, expected)

    def test_uncompressible_batches_split_before_wire_limit(self):
        rng = random.Random(73)
        frames = FrameBuffer(max_bytes=BUFFER_PCM_BYTES)
        expected = []
        for index in range(8):
            payload = bytes(rng.randrange(256) for _ in range(65536))
            item = frame(index % 2, payload)
            frames.put(item)
            expected.append((index % 2, payload))
        frames.close()
        sent = []
        for batch in batches(frames, audio_deflate=True):
            self.assertLessEqual(len(batch), MAX_PCM_AUDIO)
            self.assertLessEqual(len(zlib.compress(batch, 1)), MAX_WIRE_AUDIO)
            sent.extend(unpack_batch(batch))
            frames.acknowledge(pcm_payload_bytes(batch))
        self.assertEqual(sent, expected)

    def test_oversized_single_frame_is_split_to_endpoint_payload_limit(self):
        source = frame(1, b"x" * 70000)
        buffered = FrameBuffer(max_bytes=100000)
        buffered.put(source)
        buffered.close()
        result = [piece for batch in batches(buffered) for piece in unpack_batch(batch)]
        self.assertTrue(all(len(payload) <= 65536 for _, payload in result))
        self.assertEqual(b"".join(payload for _, payload in result), b"x" * 70000)

    def test_empty_queue_keeps_80ms_caption_poll_cadence(self):
        frames = FrameBuffer()
        batches_iter = batches(frames)
        began = time.monotonic()
        self.assertEqual(next(batches_iter), b"")
        self.assertGreaterEqual(time.monotonic() - began, 0.06)
        frames.close()
        self.assertEqual(list(batches_iter), [])
