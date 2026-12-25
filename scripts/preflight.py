"""One local browser turn. Codex supplies verified connector readbacks on stdin."""

import hashlib
import json
import math
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.exercise import example
from scripts.exercise import validate as validate_exercise
from scripts.questions import BANK, choose, heard, question, response
from src.profile_schema import profile

MOCK = ROOT / "mock"
HOME = Path.home() / "Movies/Roleplay Desk"
DESK = ROOT / "scripts/desk"
PROFILE = json.loads((MOCK / "profile.json").read_text())
REPLY_SECONDS = 20
PRACTICE_SECONDS = 600
SERVE_SECONDS = PRACTICE_SECONDS + 120
# Allow two bounded Strix display attempts and recognizer initialization.
LISTEN_SECONDS = 22
SID = re.compile(r"\d{8}-\d{6}-\d{3}")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def save(path, data):
    temp = path.with_suffix(".writing")
    temp.write_text(json.dumps(data))
    temp.replace(path)


def command(*args, content=None):
    return subprocess.check_output(
        [str(DESK), *args], text=True, input=content, timeout=6
    )


def state():
    fields = [
        line.split()[-1]
        for line in (HOME / "status.log").read_text().splitlines()
        if line.strip()
    ]
    mode = next(
        (v for v in reversed(fields) if v in ("Ready", "Starting", "Saving", "REC")),
        None,
    )
    sid = next((v for v in reversed(fields) if SID.fullmatch(v)), None)
    return mode, sid


class MissingReply(ValueError):
    """The completed check did not contain the requested spoken line."""


class PermissionBlocked(ValueError):
    """The recorder reported a missing Mac recording grant on this start."""


class RelayInterrupted(ValueError):
    """No usable caption stream for this take."""


class PollTimeout(ValueError):
    """The wait ended before its condition became true."""


def wait_for(fn, seconds, reason):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise PollTimeout(reason)


def start():
    mode, previous = state()
    require(mode == "Ready", "Recording already in progress or app not ready")
    log = HOME / "status.log"
    before = log.stat().st_size
    command("start")

    def new_session():
        mode, sid = state()
        if mode == "REC" and sid and sid != previous:
            return sid
        with log.open("rb") as journal:
            journal.seek(before)
            current = journal.read()
        if b"Recording permissions required" in current:
            raise PermissionBlocked("Check microphone and screen recording permissions")
        if b"capture failed" in current:
            raise ValueError("Recorder could not start")
        return None

    return wait_for(new_session, 10, "No new REC session. Check Mac grants.")


def rows(folder):
    log = folder / "captions.jsonl"
    if not log.exists():
        return []
    return [
        json.loads(line)
        for line in log.read_text().splitlines(keepends=True)
        if line.endswith("\n")
    ]


def mic_ready(sid):
    log = HOME / sid / "relay.log"
    if not log.is_file():
        return False
    lines = log.read_text().splitlines()
    if "monitor sources" in lines:
        return "source 1 ready" in lines

    # Older Mac relays lack packet markers. Only consider the first mic
    # callback for this exact capture. It may precede the recorder's REC line.
    seen = False
    for line in reversed((HOME / "status.log").read_text().splitlines()):
        fields = line.split()
        if fields and SID.fullmatch(fields[-1]):
            return seen and fields[-1] == sid
        if "Unsupported format for captions" in line or "relay disconnected" in line:
            return False
        if "channel 1 AudioStreamBasicDescription(" in line:
            seen = True
    return False


def send_profile(sid, data):
    result = json.loads(command("profile", sid, content=json.dumps(data)))
    require(
        result.get("saved")
        and result["mode"] == data["mode"]
        and result["session"] == sid,
        "Structured profile missing on Strix",
    )


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def relay_log(folder, *, final=False):
    path = folder / "relay.log"
    lines = []
    if path.is_file():
        with path.open() as log:
            # The relay writes on a separate thread. Ignore a partial last
            # line during monitoring, but validate the whole log at export.
            lines = [row.rstrip("\n") for row in log if final or row.endswith("\n")]
    for line in lines:
        if line.startswith(
            (
                "HTTPS captions unavailable:",
                "relay transmission exceeded",
                "relay PCM buffer reached",
                "Audio relay",
            )
        ):
            raise RelayInterrupted("Relay interrupted")
        if line.startswith("relay summary "):
            try:
                summary = json.loads(line.removeprefix("relay summary "))
            except ValueError as error:
                raise RelayInterrupted("Invalid relay summary") from error
            if (
                not isinstance(summary, dict)
                or summary.get("failure") is not None
                or summary.get("dropped") != 0
                or summary.get("endpoint_exit") != 0
                or summary.get("unacknowledged_bytes") != 0
            ):
                raise RelayInterrupted("Relay interrupted")
    return lines


def verify_capture(folder, *, longer=False, item=BANK[0]):
    log = relay_log(folder, final=True)
    events = rows(folder)
    require(
        events
        and events[-1]["role"] == "STATUS"
        and events[-1]["text"] == "Session ended",
        "Speech recognition did not shut down cleanly",
    )
    if (
        "transport https" not in log
        or "endpoint exit 0" not in log
        or "dropped 0" not in log
        or "reconnecting" in log
    ):
        raise RelayInterrupted("Relay interrupted")
    if not longer and not heard(events, item):
        raise MissingReply("Live reply not recognized in the completed transcript")
    video = folder / f"Roleplay-{folder.name}.mp4"
    for file, count in ((folder / "original.mp4", 2), (video, 1)):
        meta = json.loads(
            subprocess.check_output(
                [
                    "/opt/homebrew/bin/ffprobe",
                    "-v",
                    "error",
                    "-show_streams",
                    "-of",
                    "json",
                    str(file),
                ]
            )
        )
        streams = meta["streams"]
        require(
            sum(s["codec_type"] == "audio" for s in streams) >= count
            and any(
                s["codec_type"] == "video" and s["width"] >= 1280 and s["height"] >= 720
                for s in streams
            ),
            "Missing tracks or unreadable video",
        )
    subprocess.run(
        [
            "/opt/homebrew/bin/ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(video),
            "-f",
            "null",
            "-",
        ],
        check=True,
        timeout=20,
    )
    return digest(video)


def validate_context(data, *, fictional=False, resume_only=False):
    require(
        isinstance(data, dict) and data.get("fictional") is fictional,
        "Use the designated mock profile for practice and real context for an interview",
    )
    for key in ("resume",) if resume_only else ("job_description", "resume"):
        value = data.get(key)
        require(
            isinstance(value, str)
            and len(value.split()) >= 3
            and (
                fictional
                or " ".join(value.casefold().split())
                != " ".join(PROFILE[key].casefold().split())
            ),
            f"Missing or invalid {key}",
        )


def evidence(record, proof):
    require(
        proof.get("reviewed") is True, "Review the screen, sound and live mic reply"
    )
    require(proof.get("session") == record["session"], "Wrong take")
    if "drive" in record["targets"]:
        require(
            proof.get("sha256") == record["sha256"]
            and str(proof.get("drive_url", "")).startswith(
                "https://drive.google.com/file/d/"
            ),
            "Verify Drive checksum and URL",
        )
    if "slack" in record["targets"]:
        require(
            proof.get("slack_readback") is True
            and re.fullmatch(
                r"https://[\w.-]+\.slack\.com/archives/[A-Z0-9]+/p\d+(?:\?.*)?",
                proof.get("slack_url", ""),
            ),
            "Verify Slack post and destination",
        )


def receipt(sid):
    require(
        SID.fullmatch(sid) and (HOME / ".latest-check").read_text().strip() == sid,
        "Need latest preflight",
    )
    path = HOME / sid / "check.json"
    record = json.loads(path.read_text())
    require(
        record["session"] == sid
        and record["sha256"] == digest(path.parent / f"Roleplay-{sid}.mp4"),
        "Export changed",
    )
    return path, record


def confirm(sid, proof):
    path, record = receipt(sid)
    require(record["phase"] == "captured", "No pending check")
    evidence(record, proof)
    record.update(
        phase="passed",
        verified_at=time.time(),
        links=[proof[k] for k in ("drive_url", "slack_url") if k in proof],
    )
    save(path, record)
    print("PASSED", sid)


def real(sid, data):
    validate_context(data)
    meta = profile(dict(data, mode="real"))
    site = urlparse(data.get("site", ""))
    require(
        data.get("user_opened") is True
        and site.scheme == "https"
        and site.hostname
        and site.hostname not in ("localhost", "127.0.0.1", "::1"),
        "Wait for the user to open the actual interview site",
    )
    path, record = receipt(sid)
    require(
        record["phase"] == "passed"
        and record.get("mode") == "short"
        and record.get("transport") == "https"
        and sorted(data["targets"]) == record["targets"],
        "No matching delivery pass",
    )
    require(
        state() == ("Ready", sid),
        "A later recording or active session invalidates the check",
    )
    # Exclusive claim prevents reuse or two simultaneous real starts.
    with (path.parent / "used").open("x") as claim:
        active = start()
        claim.write(active)
        try:
            wait_for(
                lambda: any(
                    e["role"] == "STATUS" and e["text"].startswith("Listening")
                    for e in rows(HOME / active)
                ),
                LISTEN_SECONDS,
                "Speech not ready",
            )
            send_profile(active, meta)
        except Exception:
            if state() == ("REC", active):
                command("stop")
            raise
    print("REC", active)


class Check:
    def __init__(self, targets, tag=None):
        validate_context(PROFILE, fictional=True)
        self.mode = "short"
        self.item = choose(tag)
        self.meta = profile(dict(PROFILE, mode=self.mode, question_id=self.item["id"]))
        self.issue = None
        self.answer_deadline = None
        self.played = threading.Event()
        self.targets = targets
        self.phase = "idle"
        self.sid = None
        self.cancelled = threading.Event()
        self.shown = threading.Event()
        self.lock = threading.Lock()

    def poll(self, fn, seconds, reason):
        def tick():
            require(not self.cancelled.is_set(), "Cancelled")
            require(state() == ("REC", self.sid), "Capture changed")
            relay_log(HOME / self.sid)
            return fn(rows(HOME / self.sid))

        return wait_for(tick, seconds, reason)

    def interview(self):
        self.poll(
            lambda _: self.played.is_set(), 18, "Question playback did not finish"
        )
        q = self.poll(
            lambda events: question(events, self.item),
            8,
            "Selected browser question missing",
        )
        text = response(self.item)
        key = str(q["at"])
        command("example", self.sid, key, content=text)

        self.poll(
            lambda _: self.displayed(json.loads(command("context")), key),
            7,
            "Answer, profile or illustration not visible on Strix",
        )
        self.answer_deadline = time.monotonic() + REPLY_SECONDS
        self.phase = "answer"
        try:
            self.poll(
                lambda events: heard(events, self.item),
                REPLY_SECONDS,
                "Live reply not recognized",
            )
        except PollTimeout:
            # Closing the audio stream can produce the last mic segment. Only
            # the completed transcript can decide whether the reply was heard.
            pass

    def displayed(self, ctx, key):
        panel = ctx.get("display", {})
        return (
            ctx["session"] == self.sid
            and ctx["question_at"] == key
            and ctx["response"].get("text") == response(self.item)
            and ctx["response"].get("phase") == "ready"
            and panel.get("question") == key
            and panel.get("phase") == "ready"
            and panel.get("detail")
            == ("math" if self.item["detail"].startswith("$") else "code")
            and panel.get("math") is True
            and panel.get("profile") is True
        )

    def run(self):
        try:
            (HOME / ".latest-check").write_text("")
            self.sid = start()
            try:
                try:
                    self.poll(
                        lambda events: any(
                            e["role"] == "STATUS" and e["text"].startswith("Listening")
                            for e in events
                        ),
                        LISTEN_SECONDS,
                        "STT not ready",
                    )
                except PollTimeout as error:
                    raise RelayInterrupted("Strix did not start in time") from error
                try:
                    self.poll(
                        lambda _: mic_ready(self.sid), 6, "No live microphone frames"
                    )
                except PollTimeout:
                    self.issue = "mic"
                    raise
                send_profile(self.sid, self.meta)
                self.phase = "listening"
                self.interview()
                require(not self.cancelled.is_set(), "Cancelled")
                require(state() == ("REC", self.sid), "Capture changed")
                self.phase = "saving"
            finally:
                if state() == ("REC", self.sid):
                    command("stop")
            self.finalize_capture()
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            if isinstance(exc, MissingReply):
                self.issue = "reply"
            elif isinstance(exc, PermissionBlocked):
                self.issue = "permissions"
            elif isinstance(exc, RelayInterrupted):
                self.issue = "connection"
            self.phase = "failed"
            print("FAILED", exc, flush=True)

    def finalize_capture(self):
        folder = HOME / self.sid
        video = folder / f"Roleplay-{self.sid}.mp4"

        def exported():
            require(not self.cancelled.is_set(), "Cancelled")
            mode, sid = state()
            require(sid == self.sid and mode != "Starting", "Capture changed")
            relay_log(folder)
            return mode == "Ready" and video.exists()

        # Drain queued audio before the local two-track encode and decode.
        wait_for(exported, 120 if self.mode == "longer" else 105, "Export timeout")
        checksum = verify_capture(folder, longer=self.mode == "longer", item=self.item)
        require(exported(), "Capture changed")
        require(not (folder / "check.json").exists(), "Check already saved")
        record = {
            "session": self.sid,
            "phase": "captured",
            "mode": self.mode,
            "question_id": self.item["id"] if self.mode == "short" else None,
            "transport": "https",
            "targets": self.targets,
            "sha256": checksum,
        }
        if self.mode == "longer":
            record["turn_types"] = self.turn_types
        save(folder / "check.json", record)
        (HOME / ".latest-check").write_text(self.sid)
        self.phase = "captured"
        print("CAPTURED", video, checksum, flush=True)

    def public_status(self):
        result = {"phase": self.status()}
        if result["phase"] == "failed" and self.issue:
            result["issue"] = self.issue
        if (
            result["phase"] in ("answer", "listening")
            and self.answer_deadline is not None
        ):
            result["seconds_left"] = max(
                0, math.ceil(self.answer_deadline - time.monotonic())
            )
        if self.mode == "longer":
            result["mode"] = self.mode
        return result

    def status(self):
        if self.phase == "captured":
            return json.loads((HOME / self.sid / "check.json").read_text())["phase"]
        return self.phase


class Longer(Check):
    """Two linked questions with spoken answers and optional code."""

    def __init__(self, data):
        super().__init__(["drive", "slack"])
        validate_context(data, resume_only=True)
        highlight = data.get("highlight")
        require(
            isinstance(highlight, str)
            and 3 <= len(highlight.split())
            and len(highlight) <= 130
            and highlight.isprintable()
            and highlight in data["resume"],
            "Select a short, shareable, exact excerpt from the supplied résumé",
        )
        self.highlight = highlight
        self.mode = "longer"
        self.meta = profile(
            {
                "mode": self.mode,
                "candidate": data.get("candidate"),
                "vacancy": PROFILE["vacancy"],
            }
        )
        self.turn = 0
        self.turn_types = []
        self.offset = 0
        self.previous = None
        self.reason = ""

    def interview(self):
        self.answer_deadline = time.monotonic() + PRACTICE_SECONDS
        self.poll(
            lambda _: self.turn == 2,
            PRACTICE_SECONDS,
            "Two-question practice timed out",
        )
        self.highlight = ""

    def suggestion(self, at):
        ctx = json.loads(command("context"))
        if (
            ctx["session"] == self.sid
            and ctx["question_at"].split("~")[0] == str(at)
            and ctx["response"].get("phase") == "ready"
            and ctx.get("status") != "Session ended"
        ):
            return ctx["response"].get("text") or ""
        return ""

    def editor_example(self):
        """Read the current suggestion on demand. Never send a draft to Strix."""
        turn = self.turn
        if self.phase != "listening" or turn >= 2 or self.cancelled.is_set():
            return ""
        current = rows(HOME / self.sid)[self.offset :]
        for event in reversed(current):
            if event["role"] == "INTERVIEWER" and event.get("source") == 0:
                code = example(self.suggestion(event["at"]), turn)
                if (
                    self.phase == "listening"
                    and self.turn == turn
                    and not self.cancelled.is_set()
                ):
                    return code
                break
        return ""

    def advance(self, turn, solution=None, *, skip_code=False):
        self.reason = "This question has already changed. Check the current turn."
        if (
            self.phase != "listening"
            or self.cancelled.is_set()
            or self.turn >= 2
            or type(turn) is not int
            or self.turn != turn
            or type(skip_code) is not bool
            or (skip_code and solution is not None)
        ):
            return False
        if skip_code:
            value = None
        else:
            try:
                value = validate_exercise(solution, turn, self.previous)
            except ValueError as error:
                self.reason = str(error)
                return False
        self.reason = "Waiting for the spoken question, your microphone answer and the completed suggestion on Strix."
        events = rows(HOME / self.sid)
        current = events[self.offset :]
        prompts = [
            e for e in current if e["role"] == "INTERVIEWER" and e.get("source") == 0
        ]
        if not prompts or any(e["role"] == "SAMPLE" for e in current):
            return False
        question_text = " ".join(e["text"].lower() for e in prompts)
        pattern = (r"database|older clients", r"r[eé]sum[eé]|measure|example")[
            self.turn
        ]
        if not re.search(pattern, question_text):
            return False
        at = prompts[-1]["at"]
        if not any(
            e["role"] == "YOU"
            and e.get("source") == 1
            and e["at"] > at
            and len(e["text"].split()) >= 2
            for e in current
        ):
            return False
        if (
            not self.suggestion(at)
            or self.cancelled.is_set()
            or self.phase != "listening"
        ):
            return False
        # Keep only the recognized expression shape until the second turn.
        # Never write the contents of the user's editor to disk or send them to Strix.
        self.previous = value if turn == 0 and not skip_code else None
        self.turn_types.append("spoken" if skip_code else "code")
        self.reason = ""
        self.turn += 1
        self.offset = len(events)
        return True


def existing_result(sid):
    _, record = receipt(sid)
    require(record["phase"] in ("captured", "passed"), "No reviewable check")
    check = Check(record["targets"], record.get("question_id"))
    check.mode = record.get("mode", "short")
    check.sid = sid
    check.phase = "captured"
    return check


def web_server(check):
    class Web(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, mime="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'",
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            if self.path == "/status":
                return self.send(json.dumps(check.public_status()).encode())
            if (
                self.path == "/excerpt"
                and isinstance(check, Longer)
                and self.headers.get("X-Roleplay") == "mic"
            ):
                return self.send(json.dumps({"highlight": check.highlight}).encode())
            name = "mic.html" if self.path == "/" else self.path[1:]
            if name == "profile.json" and check.mode == "short":
                return self.send(
                    json.dumps(
                        {
                            k: check.item[k]
                            for k in ("id", "topic", "answer", "question")
                        }
                    ).encode()
                )
            if name not in (
                "mic.html",
                "mic.js",
                "style.css",
                *(
                    ("audio/vacancy.mp3", "audio/resume.mp3")
                    if check.mode == "longer"
                    else ("audio/short/" + check.item["id"] + ".mp3",)
                ),
            ):
                return self.send_error(404)
            self.send((MOCK / name).read_bytes(), mimetypes.guess_type(name)[0])

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("X-Roleplay") != "mic"
            ):
                return self.send_error(403)
            if self.path == "/start":
                with check.lock:
                    if check.phase != "idle":
                        return self.send_error(409)
                    check.phase = "starting"
                    threading.Thread(target=check.run).start()
                wait_for(
                    lambda: check.phase != "starting",
                    LISTEN_SECONDS + 28,
                    "Startup timeout",
                )
            elif (
                self.path == "/played"
                and check.mode == "short"
                and check.phase == "listening"
            ):
                check.played.set()
                wait_for(lambda: check.phase != "listening", 30, "Answer timeout")
            elif self.path == "/example" and isinstance(check, Longer):
                if (
                    self.headers.get("Transfer-Encoding")
                    or self.headers.get("Content-Length", "0") != "0"
                ):
                    return self.send_error(400)
                turn = check.turn
                try:
                    code = check.editor_example()
                except (KeyError, ValueError, OSError, subprocess.SubprocessError):
                    code = ""
                return self.send(json.dumps({"turn": turn, "code": code}).encode())
            elif self.path == "/advance" and isinstance(check, Longer):
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if self.headers.get("Transfer-Encoding") or not 2 <= size <= 16384:
                        return self.send_error(400)
                    self.connection.settimeout(3)
                    body = json.loads(self.rfile.read(size))
                    if (
                        not isinstance(body, dict)
                        or type(body.get("turn")) is not int
                        or body["turn"] not in (0, 1)
                    ):
                        return self.send_error(400)
                    typed = set(body) == {"turn", "solution"}
                    spoken = (
                        set(body) == {"turn", "skip_code"}
                        and type(body["skip_code"]) is bool
                        and body["skip_code"] is True
                    )
                    if not typed and not spoken:
                        return self.send_error(400)
                except (ValueError, OSError, RecursionError):
                    return self.send_error(400)
                with check.lock:
                    try:
                        if spoken:
                            accepted = check.advance(body["turn"], skip_code=True)
                        else:
                            accepted = check.advance(body["turn"], body["solution"])
                        reason = check.reason
                    except (KeyError, ValueError, OSError, subprocess.SubprocessError):
                        accepted = False
                        reason = "Check the connection and try again."
                    return self.send(
                        json.dumps(
                            {
                                "accepted": accepted,
                                **check.public_status(),
                                "reason": reason,
                            }
                        ).encode()
                    )
            elif self.path == "/shown" and check.status() == "passed":
                check.shown.set()
            elif self.path == "/cancel":
                check.cancelled.set()
            else:
                return self.send_error(404)
            self.send(json.dumps(check.public_status()).encode())

    http = ThreadingHTTPServer(("127.0.0.1", 0), Web)
    host = f"127.0.0.1:{http.server_port}"
    return http


def serve(check):
    with web_server(check) as http:
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        http.timeout = 0.5

        def deadline_for_phase():
            # A live practice must outlast all ten minutes plus recorder shutdown.
            duration = (
                SERVE_SECONDS
                if check.mode == "longer" and check.phase == "listening"
                else 600
            )
            return time.monotonic() + duration

        deadline = deadline_for_phase()
        previous = check.phase
        while time.monotonic() < deadline:
            http.handle_request()
            if check.phase != previous:
                previous = check.phase
                deadline = deadline_for_phase()
            # Background tabs can pause timers. Wait for the page to acknowledge
            # the displayed result instead of exiting immediately after confirm.
            if check.status() == "failed" or check.shown.is_set():
                deadline = min(deadline, time.monotonic() + 2)
        if check.status() != "passed":
            raise SystemExit("No completed pass")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        action = sys.argv[1]
        if action == "preflight":
            args = sys.argv[2:]
            tag = None
            if "--question" in args:
                idx = args.index("--question")
                tag = args[idx + 1]
                del args[idx : idx + 2]
            targets = sorted(set(args))
            require(
                targets in (["drive"], ["drive", "slack"], ["local"]),
                "Specify drive, drive slack or local",
            )
            serve(Check(targets, tag))
        elif action == "longer":
            serve(Longer(json.load(sys.stdin)))
        elif action == "result":
            serve(existing_result(sys.argv[2]))
        elif action == "confirm":
            confirm(sys.argv[2], json.load(sys.stdin))
        elif action == "real":
            real(sys.argv[2], json.load(sys.stdin))
    except (
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from exc
