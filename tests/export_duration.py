"""Exercise the installed Mac exporter with a continuous, two-track practice clip."""

import audioop
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path.home() / "Applications/Roleplay Desk.app/Contents/Resources"
sys.path.insert(0, str(APP))
from scripts.compress import encode, probe

SAMPLES = APP / "mock/audio/short"
SCREENS = ["question", "speak", "ready", "longer", "vacancy", "resume"]
MINUTES = 15


def ffmpeg(*args):
    return subprocess.check_output(
        ["/opt/homebrew/bin/ffmpeg", "-v", "error", "-nostdin", *args]
    )


def source(root):
    # Loop the silent video only. Encoding the two audio tracks continuously
    # avoids injecting a new AAC priming gap at every minute boundary.
    for number, name in enumerate(SCREENS * 2 + ["ready"], 1):
        frame = subprocess.check_output(
            ["git", "show", f"origin/guide-media:mac/{name}.png"]
        )
        (root / f"frame-{number}.png").write_bytes(frame)
    video = root / "minute.mp4"
    ffmpeg(
        "-framerate",
        "1/5",
        "-start_number",
        "1",
        "-i",
        root / "frame-%d.png",
        "-vf",
        "scale=1920:-2,setsar=1,fps=15",
        "-t",
        "60",
        "-an",
        "-c:v",
        "h264_videotoolbox",
        "-b:v",
        "2200k",
        "-pix_fmt",
        "yuv420p",
        video,
    )
    filters = []
    for index, (rate, delay) in enumerate([(48000, 500), (44100, 30500)], 1):
        count = rate * 60
        filters.append(
            f"[{index}:a]aresample={rate},adelay={delay}:all=1,"
            f"apad=whole_len={count},atrim=end_sample={count},"
            f"aloop=loop={MINUTES - 1}:size={count},asetpts=N/SR/TB[a{index}]"
        )
    raw = root / "original.mp4"
    ffmpeg(
        "-stream_loop",
        str(MINUTES - 1),
        "-i",
        video,
        "-i",
        SAMPLES / "001.mp3",
        "-i",
        SAMPLES / "015.mp3",
        "-filter_complex",
        ";".join(filters),
        "-map",
        "0:v",
        "-map",
        "[a1]",
        "-map",
        "[a2]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-t",
        str(60 * MINUTES),
        raw,
    )
    assert len(probe(raw)["streams"]) == 3
    return raw


def pcm(path):
    # At 1 kHz one sample represents one millisecond of offset.
    return ffmpeg("-i", path, "-vn", "-ac", "1", "-ar", "1000", "-f", "s16le", "-")


def check_audio(export):
    mix = pcm(export)
    errors = []
    for name, start in [("001", 0), ("015", 30)]:
        reference = pcm(SAMPLES / (name + ".mp3"))
        for minute in range(MINUTES):
            base = 2000 * (minute * 60 + start)
            window = mix[base : base + len(reference) + 2000]
            offset, factor = audioop.findfit(window, reference)
            assert 0.6 < factor < 1.3, (minute, name, factor)
            errors.append(abs(offset - 500))
    assert max(errors) <= 20, errors
    print(
        f"Both channels matched in all {MINUTES} minutes. Maximum offset {max(errors)} ms."
    )


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        raw = source(folder)
        encode(folder)
        export = folder / f"Roleplay-{folder.name}.mp4"
        metadata = probe(export)
        video, audio = metadata["streams"]
        assert video["width"] == 1440 and video["r_frame_rate"] == "15/1"
        assert int(video["nb_frames"]) == 15 * 60 * MINUTES
        assert audio["codec_name"] == "aac"
        assert abs(float(metadata["format"]["duration"]) - MINUTES * 60) < 0.1
        assert export.stat().st_size < raw.stat().st_size
        check_audio(export)
        print(
            f"{video['nb_frames']} frames, {raw.stat().st_size} → {export.stat().st_size} bytes."
        )


if __name__ == "__main__":
    main()
