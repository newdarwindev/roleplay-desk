"""Private-network HTTPS controller. Each active take has one temporary worker."""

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from . import desk
    from .endpoint import read_frames
else:
    import desk
    from endpoint import read_frames

CODE = Path(__file__).resolve().parent
VERSION = (CODE.parent / "VERSION").read_text().strip()
MAX_BATCH = 128 * 1024
IDLE = 30
SID = re.compile(r"[a-zA-Z0-9-]{1,64}")


class Error(Exception):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)


def require(ok, status, message):
    if not ok:
        raise Error(status, message)


def launch(sid):
    return subprocess.Popen(
        [sys.executable, "-u", str(CODE / "endpoint.py"), sid],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    )


class Take:
    def __init__(self, sid, worker, request_id):
        self.sid = sid
        self.request_id = request_id
        self.key = secrets.token_urlsafe(32)
        self.directory = Path("sessions") / sid
        require(not self.directory.exists(), 409, "Use a new session ID")
        self.directory.mkdir(mode=0o700, parents=True)
        self.child = worker(sid)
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

    def audio(self, number, data):
        require(self.child.poll() is None, 503, "Recognizer exited")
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


class Controller:
    def __init__(self, worker=launch, idle=IDLE, panel=None):
        self.current = None
        self.lock = threading.Lock()
        self.worker = worker
        self.idle = idle
        self.panel = panel

    def expire(self, force=False):
        with self.lock:
            take = self.current
            if take and (
                force
                or time.monotonic() - take.updated >= self.idle
                or take.child.poll() is not None
            ):
                self.current = None
                take.close()

    def dispatch(self, path, headers, body):
        with self.lock:
            take = self.current
            if path == "/v1/health":
                return {
                    "version": VERSION,
                    "busy": take is not None,
                    "transport": "https",
                    "idle_seconds": self.idle,
                }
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
                        self.panel()
                    take = self.current = Take(sid, self.worker, nonce)
                else:
                    require(
                        sid == take.sid and hmac.compare_digest(nonce, take.request_id),
                        409,
                        "Another take is active",
                    )
                return {"session": sid, "key": take.key}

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
                take.audio(int(headers["X-Sequence"]), body)
                take.updated = time.monotonic()
                return take.events(cursor)
            if path == "/v1/stop":
                cursor = int(headers["X-Cursor"])
                require(cursor >= 0, 400, "Bad cursor")
                code = take.close()
                self.current = None
                result = take.events(cursor)
                result["exit"] = code
                if desk.session() == take.sid:
                    result["context"] = desk.context()
                return result

            require(desk.session() == take.sid, 409, "Recognizer starting")
            if path == "/v1/context":
                return desk.context()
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
                    desk.publish(take.sid, question, text, phase)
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
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        if self.path == "/v1/health":
            self.send_json(
                200, self.server.control.dispatch(self.path, self.headers, b"")
            )
        else:
            self.send_json(404, {})

    def do_POST(self):
        try:
            require(
                not self.headers.get("Origin")
                and self.headers.get("X-Roleplay") == "1",
                403,
                "Native client required",
            )
            require(
                "Transfer-Encoding" not in self.headers, 400, "Use bounded requests"
            )
            size = int(self.headers["Content-Length"])
            require(0 <= size <= MAX_BATCH, 413, "Batch too large")
            body = self.rfile.read(size)
            require(len(body) == size, 400, "Truncated request")
            self.send_json(
                200, self.server.control.dispatch(self.path, self.headers, body)
            )
        except Error as exc:
            self.close_connection = True
            self.send_json(exc.code, {"error": str(exc)})
        except (TypeError, ValueError, KeyError, OverflowError):
            self.close_connection = True
            self.send_json(400, {"error": "Invalid request"})
        except (OSError, subprocess.SubprocessError):
            self.close_connection = True


class Server(ThreadingHTTPServer):
    def __init__(self, address, control, network, tls=None):
        self.control = control
        self.network = ipaddress.ip_network(network, strict=False)
        self.tls = tls
        super().__init__(address, Handler)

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
