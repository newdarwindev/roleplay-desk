"""Strix terminal display and manual answer publisher."""

import json
import os
import shutil
import sys
import textwrap
import time
from pathlib import Path


def session():
    return Path("active").read_text().strip() if Path("active").exists() else ""


def submit(expected, message):
    if not message.strip() or expected != session() or not expected:
        raise ValueError("Missing text or session changed")
    root = Path("sessions") / expected
    tmp = root / f".draft-{os.getpid()}"
    tmp.write_text(message.strip())
    tmp.replace(root / "answer")


def clean(text):
    return "".join(c for c in text if c.isprintable())


def render():
    w, h = shutil.get_terminal_size()
    width = max(12, w - 8)
    current = session()
    root = Path("sessions") / current
    events = root / "events.jsonl"
    items = []
    status = "Standing by"
    if events.exists():
        for line in events.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row["role"] == "STATUS":
                status = row["text"]
                continue
            color = "81" if row["role"] == "INTERVIEWER" else "180"
            items.append(
                f"\033[38;5;{color}m{row['role']}   {time.strftime('%H:%M:%S', time.localtime(row['at']))}\033[0m"
            )
            items.extend(textwrap.wrap(clean(row["text"]), width))
            items.append("")
    ans = root / "answer"
    answer = ans.read_text() if ans.exists() else "Waiting for a question…"
    lines = []
    for s in answer.splitlines():
        lines.extend(textwrap.wrap(clean(s), width, subsequent_indent="  ") or [""])
    top = max(3, min(h // 2, h - len(lines) - 9))
    body = ["\033[1;38;5;120mROLEPLAY   /   " + clean(status) + "\033[0m", "─" * width]
    body += ([""] * top + items)[-top:]
    body += ["─" * width, "\033[1;38;5;120mYOURS    /    SAY THIS\033[0m", ""]
    body += ["\033[1;97m" + line + "\033[0m" for line in lines]
    return (
        "\033[H" + "\r\n".join("   " + s + "\033[K" for s in body[: h - 1]) + "\033[J"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        submit(sys.argv[1], sys.stdin.read())
    else:
        print("\033[2J\033[?25l", end="")
        old = None
        try:
            while True:
                frame = render()
                if frame != old:
                    print(frame, end="", flush=True)
                    old = frame
                time.sleep(0.15)
        finally:
            print("\033[?25h")
