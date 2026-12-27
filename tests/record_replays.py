"""Record three passing, synthetic browser tests. Never capture the desktop."""

import argparse
import base64
import json
import os
import re
import select
import shutil
import subprocess
import tempfile
from pathlib import Path

import linked_mock
import report_browser
from playwright.sync_api import sync_playwright
from practice_browser import launch_chromium, practice
from practice_pilot import exercise as exercise_library
from practice_week import week

ROOT = Path(__file__).resolve().parents[1]
MIN_DURATION = 15
MAX_DURATION = 45


VIEWPORT = {"width": 1280, "height": 720}


def _ffmpeg():
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        import imageio_ffmpeg
    except ImportError as error:
        raise RuntimeError(
            "Install the pinned imageio-ffmpeg build dependency"
        ) from error
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args):
    return subprocess.run(
        [_ffmpeg(), *map(str, args)],
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )


def _show_pdf(page, path):
    """Show the verified preview itself, without a file URL or viewer chrome."""
    rendered = subprocess.check_output(
        ["pdftoppm", "-f", "1", "-singlefile", "-scale-to", "1440", "-png", str(path)],
        timeout=20,
    )
    if not rendered.startswith(b"\x89PNG"):
        raise RuntimeError("Could not render the synthetic daily report")
    page.goto("about:blank")
    page.set_content(
        '<body style="background:#102634;margin:0"><img alt="Daily practice report" '
        'style="display:block;width:810px;margin:auto" src="data:image/png;base64,'
        + base64.b64encode(rendered).decode("ascii")
        + '"></body>'
    )
    page.locator("img").evaluate("image => image.decode()")
    page.wait_for_timeout(4500)
    page.evaluate("window.scrollTo({top:document.body.scrollHeight,behavior:'smooth'})")
    page.wait_for_timeout(4000)


def _record_report(browser, folder):
    from scripts.practice_report import ingest

    with tempfile.TemporaryDirectory(prefix="desk-report-replay-") as temporary:
        home = Path(temporary)
        folder.mkdir(parents=True, mode=0o700)
        process = subprocess.Popen(
            [
                str(ROOT / "scripts/desk"),
                "report",
                "--directory",
                str(home / "reports"),
                "session",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, "HOME": str(home), "PYTHONNOUSERSITE": "1"},
            text=True,
            cwd=home,
        )
        try:
            ready, _, _ = select.select([process.stdout], [], [], 15)
            if not ready:
                raise RuntimeError("Synthetic report server did not start in time")
            url = process.stdout.readline().strip()
            if not url.startswith("http://127.0.0.1:"):
                raise RuntimeError("Synthetic report server did not start")
            context = browser.new_context(
                viewport=VIEWPORT,
                timezone_id="Asia/Tbilisi",
                record_video_dir=str(folder),
                record_video_size=VIEWPORT,
            )
            page = context.new_page()
            try:

                def checkpoint(target, name):
                    if name == "review":
                        # The ordinary test also exercises a 360px viewport.
                        target.set_viewport_size(VIEWPORT)
                        target.locator("#turns").scroll_into_view_if_needed()
                        # Prior synthetic days give the saved PDF real trend data.
                        ingest(home / "reports", home, json.dumps(week()[:-1]).encode())
                    target.wait_for_timeout(2800 if name == "report-saved" else 2100)

                report_browser.exercise(page, url, home, checkpoint=checkpoint)
                _show_pdf(page, home / "preview.pdf")
            finally:
                context.close()
            videos = list(folder.glob("*.webm"))
            if len(videos) != 1:
                raise RuntimeError("Expected one Playwright report recording")
            return videos[0]
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if process.stdout:
                process.stdout.close()
            if process.stderr:
                process.stderr.close()


def _record_linked(browser, folder):
    def checkpoint(page, name):
        page.wait_for_timeout(
            4000 if name in ("first-question", "final-answer") else 2600
        )

    with tempfile.TemporaryDirectory(prefix="desk-linked-replay-") as temporary:
        folder.mkdir(parents=True, mode=0o700)
        with linked_mock.practice(browser, Path(temporary), video_dir=folder) as test:
            video = test[0].video
            linked_mock.typed(*test, checkpoint=checkpoint)
        return Path(video.path())


def _record_library(browser, folder):
    from scripts.practice_report import ingest

    folder.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="desk-library-replay-") as temporary:
        home = Path(temporary)
        ingest(home / "Reports", home, json.dumps(week()).encode())
        with practice(
            browser, home, storage=False, video_dir=folder, timezone_id="Asia/Tbilisi"
        ) as page:
            video = page.video
            exercise_library(page, home, visual=True)
        return Path(video.path())


def _probe(path):
    result = _run(["-hide_banner", "-xerror", "-i", path, "-f", "null", "-"])
    text = result.stderr
    video = re.search(
        r"Stream #\d+:\d+.*Video: (\w+).*?, (yuv\w+)", text, re.IGNORECASE
    )
    dimensions = re.search(r"\b(\d{3,5})x(\d{3,5})\b", text)
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not video or video.group(1).lower() != "h264" or video.group(2) != "yuv420p":
        raise RuntimeError(f"Unexpected MP4 video format in {path.name}")
    if re.search(r"Stream #\d+:\d+.*Audio:", text):
        raise RuntimeError(f"Expected a silent MP4: {path.name}")
    if not dimensions or dimensions.groups() != ("1280", "720"):
        raise RuntimeError(f"Unexpected MP4 dimensions in {path.name}")
    if not duration:
        raise RuntimeError(f"Could not read MP4 duration: {path.name}")
    seconds = (
        int(duration.group(1)) * 3600
        + int(duration.group(2)) * 60
        + float(duration.group(3))
    )
    if not MIN_DURATION <= seconds <= MAX_DURATION:
        raise RuntimeError(f"Unexpected replay duration {seconds:.1f}s: {path.name}")
    content = path.read_bytes()
    boxes = []
    cursor = 0
    while cursor + 8 <= len(content):
        size = int.from_bytes(content[cursor : cursor + 4], "big")
        kind = content[cursor + 4 : cursor + 8]
        if size == 1:
            size = int.from_bytes(content[cursor + 8 : cursor + 16], "big")
        if size < 8 or cursor + size > len(content):
            break
        boxes.append(kind)
        cursor += size
    if (
        b"moov" not in boxes
        or b"mdat" not in boxes
        or boxes.index(b"moov") > boxes.index(b"mdat")
    ):
        raise RuntimeError(f"MP4 is not fast-start: {path.name}")
    return seconds


def _convert(source, destination, poster):
    _run(
        [
            "-y",
            "-i",
            source,
            "-map",
            "0:v:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-vf",
            "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1",
            "-movflags",
            "+faststart",
            destination,
        ]
    )
    duration = _probe(destination)
    print(f"{destination.name} verified at 1280×720, {duration:.2f}s, H.264, silent")
    _run(
        [
            "-y",
            "-ss",
            {
                "daily-report": str(duration - 7),
                "linked-mock": "8",
                "practice-library": str(duration - 3),
            }[destination.stem],
            "-i",
            destination,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            poster,
        ]
    )
    if not Path(poster).read_bytes().startswith(b"\xff\xd8"):
        raise RuntimeError(f"Could not create JPEG poster: {poster}")
    os.chmod(destination, 0o600)
    os.chmod(poster, 0o600)


def record(directory):
    output = Path(directory)
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a fresh output directory that does not exist")
    output.mkdir(mode=0o700, parents=True)
    os.chmod(output, 0o700)
    with tempfile.TemporaryDirectory(prefix="desk-replay-webm-") as temporary:
        temp = Path(temporary)
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                videos = {
                    "daily-report": _record_report(browser, temp / "daily"),
                    "linked-mock": _record_linked(browser, temp / "linked"),
                    "practice-library": _record_library(browser, temp / "library"),
                }
            finally:
                browser.close()
        for name, source in videos.items():
            _convert(source, output / (name + ".mp4"), output / (name + ".jpg"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="fresh output directory")
    record(parser.parse_args().directory)
