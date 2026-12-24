"""Strix practice display. A response belongs to one session and one question."""

import json
import os
import shutil
import sys
import textwrap
import time
from pathlib import Path

RESET = "\033[0m"


def session():
    try:
        return Path("active").read_text().strip()
    except FileNotFoundError:
        return ""


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def context():
    current = session()
    root = Path("sessions") / current
    events = root / "events.jsonl"
    rows = []
    status = "Standing by"
    question = ""
    started = stopped = None
    if current and events.exists():
        for line in events.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row["role"] == "STATUS":
                status = row["text"]
                if started is None:
                    started = row["at"]
                if status == "Session ended":
                    stopped = row["at"]
            else:
                if row["role"] == "INTERVIEWER":
                    question = str(row["at"])
                rows.append(row)
    response = read_json(root / "response.json")
    if response.get("question") != question:
        response = {}
    return {
        "session": current,
        "status": status,
        "question_at": question,
        "recent": rows[-8:],
        "response": response,
        "audio": read_json(root / "audio.json"),
        "activity": read_json(root / "activity.json"),
        "network": read_json(root / "network.json"),
        "display": read_json(root / "display.json"),
        "started": started,
        "stopped": stopped,
    }


def check(expected, question=None):
    state = context()
    if (
        not expected
        or expected != state["session"]
        or state["status"] == "Session ended"
    ):
        raise ValueError("Session changed or ended")
    if question is not None and question != state["question_at"]:
        raise ValueError("Question changed. Read current context.")
    return state["question_at"]


def publish(expected, question, message, phase, origin="codex"):
    check(expected, question)
    root = Path("sessions") / expected
    tmp = root / f".draft-{os.getpid()}"
    prev = read_json(root / "response.json")
    if (
        prev.get("question") != question
        or phase == "waiting"
        or prev.get("phase") == "ready"
    ):
        prev = {}
    now = time.time()
    first = prev.get("first") or (now if message else None)
    tmp.write_text(
        json.dumps(
            {
                "question": question,
                "phase": phase,
                "text": message,
                "at": now,
                "origin": origin,
                "start": prev.get("start", now),
                "first": first,
                "first_chars": prev.get("first_chars") or len(message),
                "updates": prev.get("updates", 0)
                + int(message != prev.get("text", "")),
            }
        )
    )
    tmp.replace(root / "response.json")


def submit(expected, message, question=None):
    if not message.strip():
        raise ValueError("Missing answer")
    publish(expected, check(expected, question), message.strip(), "ready")


def stream(expected, question, lines):
    check(expected, question)
    parts = []
    publish(expected, question, "", "waiting")
    for line in lines:
        if line.strip() == ".":
            if not parts:
                raise ValueError("No answer received")
            publish(expected, question, "\n".join(parts), "ready")
            return
        if parts or line.strip():
            parts.append(line.rstrip("\r\n"))
            publish(expected, question, "\n".join(parts), "streaming")
    publish(expected, question, "\n".join(parts), "interrupted")
    raise ValueError("Stream closed before final period")


def clean(text):
    return "".join(c for c in text if c.isprintable())


def color(code, text):
    return f"\033[38;5;{code}m{text}{RESET}"


def large(text, scale):
    return f"\033]66;s={scale};{text}\a" if scale > 1 else text


def render():
    w, h = shutil.get_terminal_size()
    width = max(12, w - 8)
    state = context()
    response = state["response"]
    audio = state["audio"]
    status = state["status"]
    now = time.time()
    spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(now * 7) % 10]
    ended = status == "Session ended"
    live = status.startswith("Listening")
    stalled = live and audio and now - audio["at"] > 5
    if stalled:
        status = "Audio interrupted · waiting for reconnection"
    elif live and audio:
        status = audio["state"] + "   /   " + status.split("·")[-1].strip()
    phase = response.get("phase", "")
    message = response.get("text", "")
    age = max(0, int(now - float(response.get("at") or state["question_at"] or now)))
    accent = 120
    if ended:
        label = "SESSION ENDED"
        message = message or "Recording stopped"
    elif not state["session"]:
        label = "STANDBY"
        message = "Waiting for the Mac to start"
    elif stalled:
        label = "AUDIO INTERRUPTED"
        accent = 209
        message = "Waiting for audio to resume"
    elif phase == "ready":
        label = "✓  RESPONSE READY"
    elif phase == "interrupted" or (phase in ("waiting", "streaming") and age > 30):
        label = (
            "RESPONSE INTERRUPTED"
            if phase == "interrupted"
            else f"WAITING FOR CODEX   {age}s"
        )
        accent = 209
        message = message or "Waiting for the operator"
    elif phase == "streaming":
        label = f"{spin}  STREAMING FROM CODEX"
        message += " ▌"
        accent = 81
    elif phase == "waiting" or state["question_at"]:
        label = f"{spin}  WAITING FOR CODEX   {age}s"
        message = "Waiting for the first line…"
        accent = 222
    elif live:
        label = "READY FOR QUESTION"
        message = "Waiting for the interviewer…"
        if audio.get("state") in ("Interviewer speaking", "Transcribing browser audio"):
            message = audio["state"] + "…"
            label = spin + "  LISTENING"
    else:
        label = spin + "  STARTING"
        message = "Loading speech recognition…"
        accent = 222

    scale = 2 if w >= 84 and h >= 23 else 1
    history = []
    for row in state["recent"]:
        role = clean(row["role"])
        stamp = time.strftime("%H:%M:%S", time.localtime(row["at"]))
        prefix = f"{role:<12} {stamp}   "
        text = clean(row["text"])
        lines = textwrap.wrap(text, max(10, width - len(prefix))) or [""]
        history.append(color(81 if role == "INTERVIEWER" else 180, prefix) + lines[0])
        history.extend(" " * len(prefix) + s for s in lines[1:])
    if not history:
        history = ["The transcript will appear here."]
    answer = []
    for line in message.splitlines():
        answer.extend(
            textwrap.wrap(
                clean(line), max(10, width // scale - 1), subsequent_indent="  "
            )
            or [""]
        )
    top = max(2, min(7, h // 5, h - 9 - len(answer) * scale))
    header = "ROLEPLAY DESK   /   " + clean(status)
    body = [
        color(81 if live and not stalled else 222, header[:width]),
        color(60, "─" * width),
    ]
    body += (history[-top:] + [""] * top)[:top]
    body += [
        "",
        color(accent, "━" * width),
        "\033[1m"
        + color(accent, large(("SAY THIS  /  " + label)[: width // scale], scale)),
        *([None] * (scale - 1)),
        "",
    ]
    room = max(1, (h - len(body) - 1) // scale)
    if len(answer) > room:
        answer = answer[:room]
        answer[-1] = answer[-1][: max(1, width // scale - 4)] + "…"
    for line in answer:
        body.append("\033[1m" + color(231 if response else accent, large(line, scale)))
        body.extend([None] * (scale - 1))
    # Absolute cursor positions keep the second half of each large glyph intact.
    rows = ["\033[?2026h\033[H\033[2J"]
    for i, line in enumerate(body[: h - 1], 1):
        if line:
            rows.append(f"\033[{i};4H" + line)
    rows.append("\033[?2026l")
    return "".join(rows)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print("\033[2J\033[?25l", end="")
        old = None
        try:
            while True:
                frame = render()
                if frame != old:
                    print(frame, end="", flush=True)
                    old = frame
                time.sleep(0.12)
        finally:
            print("\033[?25h")
    elif sys.argv[1] == "--context":
        print(json.dumps(context(), ensure_ascii=False))
    elif sys.argv[1] == "--stream":
        stream(sys.argv[2], sys.argv[3], sys.stdin)
    else:
        submit(
            sys.argv[1], sys.stdin.read(), sys.argv[2] if len(sys.argv) > 2 else None
        )
