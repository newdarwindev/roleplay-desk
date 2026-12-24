import io
import struct
import unittest

from scripts.relay import packets


class Relay(unittest.TestCase):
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
        self.assertFalse(list(packets(io.BytesIO(struct.pack("<4I", 0, 48000, 4, 8)))))

    def test_reject_bad_input(self):
        for data in [
            (2, 48000, 2, 0),
            (1, 0, 2, 0),
            (0, 16000, 3, 0),
            (0, 16000, 4, 2000000),
        ]:
            with self.assertRaises(ValueError):
                list(packets(io.BytesIO(struct.pack("<4I", *data))))
