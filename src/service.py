"""Private-network HTTPS controller. Each active take has one temporary worker."""

import fcntl
import hmac
import io
import ipaddress
import json
import os
import queue
import re
import secrets
import signal
import ssl
import subprocess
import sys
import threading
import time
import zlib
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from . import (
        browser_views,
        controls,
        desk,
        logbook,
        session_awake,
        telemetry,
        web_assets,
    )
    from .endpoint import read_frames
else:
    import browser_views
    import controls
    import desk
    import logbook
    import session_awake
    import telemetry
    import web_assets
    from endpoint import read_frames

CODE = Path(__file__).resolve().parent
VERSION = (CODE.parent / "VERSION").read_text().strip()
MAX_BATCH = 128 * 1024
MAX_PCM_AUDIO = 512 * 1024
IDLE = 30
SID = re.compile(r"[a-zA-Z0-9-]{1,64}")


class Error(Exception):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)


def require(ok, status, message):
    if not ok:
        raise Error(status, message)


def unpack_audio(data, encoding):
    """Decode a single bounded zlib stream after the take is authenticated."""
    if encoding == "identity":
        return data
    require(encoding == "deflate", 415, "Unsupported audio encoding")
    stream = zlib.decompressobj()
    try:
        pcm = stream.decompress(data, MAX_PCM_AUDIO + 1)
    except zlib.error:
        raise Error(400, "Invalid audio compression") from None
    require(len(pcm) <= MAX_PCM_AUDIO, 413, "Decoded audio too large")
    require(
        stream.eof and not stream.unused_data and not stream.unconsumed_tail,
        400,
        "Incomplete or trailing audio data",
    )
    return pcm


def launch(sid):
    return subprocess.Popen(
        [sys.executable, "-u", str(CODE / "endpoint.py"), sid],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    )


def retire_panel(sid):
    root = Path("sessions") / sid
    if not root.is_dir():
        telemetry.clear_previews(sid)
        return
    with (root / "view.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (root / "processes.json").unlink(missing_ok=True)
        telemetry.clear_previews(sid)


class Take:
    def __init__(self, sid, worker, request_id):
        self.sid = sid
        self.request_id = request_id
        self.key = secrets.token_urlsafe(32)
        self.directory = Path("sessions") / sid
        require(not self.directory.exists(), 409, "Use a new session ID")
        self.directory.mkdir(mode=0o700, parents=True)
        self.child = worker(sid)
        self.network = telemetry.Network(self.directory, self.child.pid)
        telemetry.write(
            self.directory / "processes.json",
            {"service": os.getpid(), "speech": self.child.pid},
        )
        self.received = set()
        self.frames = 0
        self.profile = None
        self.saved = 0
        self.updated = time.monotonic()
        self.number = 0
        self.last = None
        self.pending = queue.Queue(maxsize=48)
        self.writer = threading.Thread(target=self.feed, daemon=True)
        self.writer.start()

    def feed(self):
        try:
            with self.child.stdin as stream:
                while (packet := self.pending.get()) is not None:
                    stream.write(packet)
                    stream.flush()
        except (ValueError, OSError):
            pass

    def audio(self, number, data, headers):
        require(self.child.poll() is None, 503, "Recognizer exited")
        wire_size = len(data)
        data = unpack_audio(data, headers.get("Content-Encoding", "identity"))
        if number == self.number - 1 and data == self.last:
            return
        require(number == self.number, 409, "Audio out of sequence")
        for _ in read_frames(io.BytesIO(data)):
            pass
        if data:
            try:
                self.pending.put_nowait(data)
            except queue.Full:
                raise Error(503, "Recognizer busy") from None
        self.last = data
        self.number += 1
        self.network.update(
            headers, wire_size, self.number, self.pending.qsize(), pcm_size=len(data)
        )
        if self.profile and time.monotonic() - self.saved > 8:
            logbook.save(self.sid, self.directory)
            self.saved = time.monotonic()

    def preview(self, data):
        require(
            4 < len(data) <= MAX_BATCH
            and data.startswith(b"\xff\xd8\xff")
            and data.endswith(b"\xff\xd9"),
            400,
            "Expected JPEG preview",
        )
        directory = telemetry.preview_path(self.sid)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.frames += 1
        name = f"{self.frames:06d}"
        tmp = directory / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(directory / (name + ".jpg"))
        # Bounded temporary thumbnail history, never accessible over HTTP.
        if self.frames > 60:
            (directory / f"{self.frames - 60:06d}.jpg").unlink(missing_ok=True)
        return {"frame": self.frames}

    def events(self, offset):
        require(offset >= 0, 400, "Bad cursor")
        path = self.directory / "events.jsonl"
        data = []
        if path.exists():
            with path.open("rb") as journal:
                journal.seek(offset)
                for row in journal:
                    if not row.endswith(b"\n"):
                        break
                    data.append(json.loads(row))
                    offset += len(row)
        return {"cursor": offset, "events": data, "next": self.number}

    def close(self):
        self.key = ""
        try:
            if self.writer.is_alive():
                self.pending.put(None, timeout=2)
            return self.child.wait(timeout=18)
        except (subprocess.TimeoutExpired, queue.Full):
            self.child.kill()
            return self.child.wait()
        finally:
            self.writer.join(1)
            self.network.update({}, 0, self.number, 0, ended=True)
            for name in ("partial.json", "clients.json"):
                (self.directory / name).unlink(missing_ok=True)
            retire_panel(self.sid)
            if self.profile:
                logbook.save(self.sid, self.directory, final=True)


class Controller:
    def __init__(self, worker=launch, idle=IDLE, panel=None, awake=None):
        self.current = None
        self.lock = threading.Lock()
        self.worker = worker
        self.idle = idle
        self.panel = panel
        self.awake = awake if awake is not None else session_awake.from_environment()
        self.views = browser_views.BrowserViews()
        self.delivery = None

    def expire(self, force=False):
        with self.lock:
            take = self.current
            if take and (
                force
                or time.monotonic() - take.updated >= self.idle
                or take.child.poll() is not None
            ):
                self.current = None
                try:
                    take.close()
                finally:
                    self._stop_awake(take.sid)
            self.views.expire(self.current.sid if self.current else "")

    def web_panel(self, sid):
        if not self.current or sid != self.current.sid:
            raise browser_views.Expired()
        require(desk.session() == sid, 409, "Recognizer starting")
        state = controls.snapshot(desk.context(local=True))
        if state["session"] != sid or state["status"] == "Session ended":
            raise browser_views.Expired()
        state["mode"] = (self.current.profile or {}).get("mode", "")
        return state

    def browser(self, path, token, body):
        with self.lock:
            self.views.expire(self.current.sid if self.current else "")
            reply = self.views.page(path, token, json.loads(body), self.web_panel)
        # The Mac resolves buttons through its existing, revision-checked
        # control path. Never hold the audio/session lock while it responds.
        if isinstance(reply, browser_views.Command):
            require(reply.ready.wait(5), 503, "Mac did not acknowledge")
            return reply.result
        return reply

    def _start_awake(self, sid):
        # Desktop integration is optional. A failed hold cannot cancel a take.
        with suppress(OSError, RuntimeError, subprocess.SubprocessError):
            self.awake.start(sid)

    def _stop_awake(self, sid):
        with suppress(OSError, RuntimeError, subprocess.SubprocessError):
            self.awake.stop(sid)

    def dispatch(self, path, headers, body):
        with self.lock:
            take = self.current
            if path == "/v1/health":
                health = {
                    "version": VERSION,
                    "busy": take is not None,
                    "transport": "https",
                    "idle_seconds": self.idle,
                }
                if getattr(self.awake, "enabled", False):
                    health["session_awake"] = self.awake.status
                return health
            if path == "/v1/browser":
                self.views.expire(take.sid if take else "")
                sid = ""
                if headers.get("Authorization"):
                    require(
                        take is not None
                        and hmac.compare_digest(
                            headers["Authorization"], "Bearer " + take.key
                        ),
                        403,
                        "Session unavailable",
                    )
                    sid = take.sid
                return self.views.native(sid, json.loads(body))
            if path == "/v1/sessions":
                request = json.loads(body)
                sid = request["session"]
                nonce = request["request_id"]
                require(
                    SID.fullmatch(sid) and re.fullmatch(r"[A-Za-z0-9_-]{32,64}", nonce),
                    400,
                    "Invalid session",
                )
                if take is None:
                    if self.panel:
                        try:
                            self.panel()
                        except (OSError, subprocess.SubprocessError):
                            # No worker or session files exist yet. The same
                            # start request may safely try this display again.
                            raise Error(503, "Display not ready") from None
                    take = self.current = Take(sid, self.worker, nonce)
                    self.delivery = None
                    self._start_awake(take.sid)
                else:
                    require(
                        sid == take.sid and hmac.compare_digest(nonce, take.request_id),
                        409,
                        "Another take is active",
                    )
                return {"session": sid, "key": take.key, "audio_deflate": True}

            if path in ("/v1/activity", "/v1/presence") and not take and self.delivery:
                sid, key, expires = self.delivery
                require(
                    time.monotonic() < expires
                    and desk.session() == sid
                    and hmac.compare_digest(
                        headers.get("Authorization", ""), "Bearer " + key
                    ),
                    403,
                    "Delivery status unavailable",
                )
                data = json.loads(body)
                if path == "/v1/presence":
                    require(data["role"] == "upload", 400, "Delivery only")
                    return telemetry.presence(Path("sessions") / sid, data)
                require(
                    data["job"] in ("encode", "review", "drive", "slack"),
                    400,
                    "Delivery only",
                )
                return telemetry.report(
                    Path("sessions") / sid,
                    data["job"],
                    data["phase"],
                    data.get("size", 0),
                )
            require(
                take is not None
                and hmac.compare_digest(
                    headers.get("Authorization", ""), "Bearer " + take.key
                ),
                403,
                "Session unavailable",
            )
            if path == "/v1/audio":
                cursor = int(headers["X-Cursor"])
                require(cursor >= 0, 400, "Bad cursor")
                take.audio(int(headers["X-Sequence"]), body, headers)
                take.updated = time.monotonic()
                return take.events(cursor)
            if path == "/v1/stop":
                cursor = int(headers["X-Cursor"])
                require(cursor >= 0, 400, "Bad cursor")
                try:
                    code = take.close()
                finally:
                    self.current = None
                    self.views.expire("")
                    self._stop_awake(take.sid)
                result = take.events(cursor)
                result["exit"] = code
                if desk.session() == take.sid:
                    result["context"] = desk.context()
                    # Single-purpose status capability. No transcript, audio, or session access.
                    key = secrets.token_urlsafe(32)
                    self.delivery = (take.sid, key, time.monotonic() + 3600)
                    result["delivery"] = {"session": take.sid, "key": key}
                return result

            require(desk.session() == take.sid, 409, "Recognizer starting")
            if path == "/v1/presence":
                return telemetry.presence(take.directory, json.loads(body))
            if path == "/v1/activity":
                data = json.loads(body)
                return telemetry.report(
                    take.directory, data["job"], data["phase"], data.get("size", 0)
                )
            if path == "/v1/profile":
                data = logbook.profile(json.loads(body))
                if take.profile is None:
                    take.profile = logbook.start(take.sid, data, take.network.start)
                require(data == take.profile, 409, "Profile already assigned")
                telemetry.report(take.directory, "resume", "done", len(body))
                return {
                    "session": take.sid,
                    "mode": take.profile["mode"],
                    "saved": True,
                }
            if path == "/v1/preview":
                return take.preview(body)
            if path == "/v1/panel":
                return self.web_panel(take.sid)
            if path == "/v1/execute":
                try:
                    return controls.enqueue(
                        desk.context(local=True), json.loads(body), take.received
                    )
                except ValueError as exc:
                    raise Error(409, str(exc)) from exc
            if path == "/v1/problem":
                return desk.problem_context(take.sid)
            if path == "/v1/reset":
                data = json.loads(body)
                number = data["number"]
                require(type(number) is int and number > 0, 400, "Invalid problem")
                previous = desk.context()["problem"]
                if number + 1 == previous["number"]:
                    return {
                        "session": take.sid,
                        "problem": previous,
                        "question_at": desk.context()["question_at"],
                    }
                return desk.reset_problem(
                    take.sid,
                    number,
                    question=data.get("question"),
                    origin="codex" if data.get("question") else "mac",
                )
            if path == "/v1/context":
                ctx = desk.context()
                telemetry.report(
                    take.directory, "context", "done", len(json.dumps(ctx).encode())
                )
                return ctx
            if path == "/v1/answer":
                request = json.loads(body)
                phase = request["phase"]
                text = request["text"]
                require(
                    phase in ("waiting", "streaming", "ready", "interrupted")
                    and isinstance(text, str)
                    and len(text) <= 8000,
                    400,
                    "Bad answer",
                )
                require(phase != "ready" or text.strip(), 400, "Empty answer")
                question = request["question"]
                require(isinstance(question, str) and question, 400, "Missing question")
                try:
                    origin = request.get("origin", "codex")
                    require(origin in ("codex", "mock"), 400, "Unknown answer source")
                    desk.publish(take.sid, question, text, phase, origin)
                    if phase == "ready" and (take.profile or origin == "codex"):
                        logbook.answer(take.directory, question, text, origin)
                        if take.profile:
                            logbook.save(take.sid, take.directory)
                    telemetry.report(
                        take.directory, "response", "done", len(text.encode())
                    )
                except ValueError as exc:
                    raise Error(409, str(exc)) from exc
                return {"phase": phase}
            raise Error(404, "Unknown endpoint")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        encoded = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_HEAD(self):
        if (
            self.server.tls
            and self.headers.get("Host") == browser_views.HOST
            and self.server.panel_files().serve(self)
        ):
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path == "/v1/health":
            self.send_json(
                200, self.server.control.dispatch(self.path, self.headers, b"")
            )
        elif (
            self.server.tls
            and self.headers.get("Host") == browser_views.HOST
            and self.server.panel_files().serve(self)
        ):
            return
        else:
            self.send_json(404, {})

    def do_POST(self):
        try:
            remote = self.path in browser_views.ROUTES
            if remote:
                require(
                    self.server.tls
                    and self.headers.get("Host") == browser_views.HOST
                    and self.headers.get("Origin") == browser_views.ORIGIN
                    and self.headers.get_content_type() == "application/json"
                    and not self.headers.get("Authorization")
                    and not self.headers.get("X-Roleplay"),
                    403,
                    "Open the paired Strix page",
                )
            else:
                require(
                    not self.headers.get("Origin")
                    and self.headers.get("X-Roleplay") == "1",
                    403,
                    "Native client required",
                )
            require(
                "Transfer-Encoding" not in self.headers, 400, "Use bounded requests"
            )
            encodings = self.headers.get_all("Content-Encoding", [])
            require(
                not encodings
                or encodings == ["identity"]
                or (self.path == "/v1/audio" and encodings == ["deflate"]),
                415,
                "Unsupported content encoding",
            )
            size = int(self.headers["Content-Length"])
            require(0 <= size <= (512 if remote else MAX_BATCH), 413, "Batch too large")
            body = self.rfile.read(size)
            require(len(body) == size, 400, "Truncated request")
            if remote:
                reply = self.server.control.browser(
                    self.path, self.headers.get("X-Desk-View", ""), body
                )
            else:
                reply = self.server.control.dispatch(self.path, self.headers, body)
            self.send_json(200, reply)
        except browser_views.Expired:
            self.close_connection = True
            self.send_json(410, {"error": "View ended"})
        except Error as exc:
            self.close_connection = True
            self.send_json(exc.code, {"error": str(exc)})
        except (TypeError, ValueError, KeyError, OverflowError):
            self.close_connection = True
            self.send_json(400, {"error": "Invalid request"})
        except (OSError, subprocess.SubprocessError):
            self.close_connection = True
            self.send_json(503, {"error": "Display or recognizer unavailable"})


class Server(ThreadingHTTPServer):
    def __init__(self, address, control, network, tls=None):
        self.control = control
        self.network = ipaddress.ip_network(network, strict=False)
        self.tls = tls
        self.files = None
        super().__init__(address, Handler)

    def panel_files(self):
        if self.files is None:
            self.files = web_assets.PanelFiles(CODE.parent / "panel")
        return self.files

    def verify_request(self, request, client):
        request.settimeout(10)
        return ipaddress.ip_address(client[0]) in self.network

    def finish_request(self, request, client_address):
        try:
            if self.tls:
                with self.tls.wrap_socket(request, server_side=True) as wrapped:
                    super().finish_request(wrapped, client_address)
            else:
                super().finish_request(request, client_address)
        except OSError:
            pass

    def service_actions(self):
        self.control.expire()

    def server_close(self):
        super().server_close()
        self.control.expire(force=True)


def show_panel():
    subprocess.run([str(CODE / "panel.sh")], check=True, timeout=7)


def main():
    os.umask(0o077)
    logbook.recover()
    previous = desk.session()
    if previous and SID.fullmatch(previous):
        retire_panel(previous)
    interface = ipaddress.ip_interface(sys.argv[1])
    if (
        not interface.ip.is_private
        or interface.ip.is_unspecified
        or interface.network.prefixlen < 8
    ):
        raise SystemExit("Configure the private LAN interface and prefix")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(*sys.argv[2:4])
    control = Controller(panel=show_panel)
    with Server(
        (str(interface.ip), 47652), control, str(interface.network), tls
    ) as server:
        signal.signal(
            signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start()
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
