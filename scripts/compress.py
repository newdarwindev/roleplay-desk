import json
import subprocess
import sys
from pathlib import Path

FF = "/opt/homebrew/bin/"


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                FF + "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ]
        )
    )


def encode(folder):
    raw = folder / "original.mp4"
    partial = folder / "encoding.mp4"
    meta = probe(raw)
    audio = [s for s in meta["streams"] if s["codec_type"] == "audio"]
    if not audio:
        raise ValueError("Missing audio")
    mix = (
        ["-map", "0:a:0", "-af", "aresample=async=1:first_pts=0,apad"]
        if len(audio) == 1
        else [
            "-filter_complex",
            (
                "[0:a:0]aresample=48000:async=1:first_pts=0[sys];"
                "[0:a:1]aresample=48000:async=1:first_pts=0[mic];"
                "[sys][mic]amix=inputs=2:normalize=0,alimiter=limit=0.94:latency=1,apad[a]"
            ),
            "-map",
            "[a]",
        ]
    )
    subprocess.run(
        [
            FF + "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(raw),
            "-map",
            "0:v:0",
            *mix,
            "-t",
            str(meta["format"]["duration"]),
            "-vf",
            "scale=1440:-2:flags=lanczos,fps=15",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(partial),
        ],
        check=True,
    )
    result = probe(partial)
    if (
        abs(float(result["format"]["duration"]) - float(meta["format"]["duration"])) > 1
        or len(result["streams"]) != 2
    ):
        raise ValueError("Output verification failed")
    subprocess.run(
        [
            FF + "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(partial),
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    partial.replace(folder / ("Roleplay-" + folder.name + ".mp4"))


if __name__ == "__main__":
    encode(Path(sys.argv[1]))
