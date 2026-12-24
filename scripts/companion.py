"""Local browser and floating panel for a single Mac. No audio or field data.

The app opens each view with a fresh loopback-only capability. The fragment
never reaches the HTTP server or the Strix service. A view expires on stop
and cannot silently follow a different recording.
"""

import http.client
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from . import client
else:
    import client

ROOT = Path(__file__).resolve().parents[1] / "panel"
UNAVAILABLE = (
    ValueError,
    OSError,
    KeyError,
    client.Unavailable,
    http.client.HTTPException,
)


def assets(root):
    """Only files directly used by the renderer, its CSS and font families."""
    paths = {"index.html"}
    paths.update(
        re.findall(
            r'(?:src|href)="([^"]+\.(?:css|js))"', (root / "index.html").read_text()
        )
    )
    for css in tuple(paths):
        if css.endswith(".css"):
            for match in re.findall(
                r"""url\(['"]?([^'")]+\.woff2)['"]?\)""", (root / css).read_text()
            ):
                paths.add(str(Path(css).parent / match))
    for path in paths:
        if (
            not (root / path).resolve().is_relative_to(root.resolve())
            or not (root / path).is_file()
        ):
            raise ValueError("Unexpected web asset")
    return paths


def pack(dest):
    for name in assets(ROOT):
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest / name)
    # Include the notices of bundled libraries, without shipping package tools.
    modules = ROOT / "node_modules"
    with (dest / "Notices.txt").open("w") as out:
        for item in [
            ROOT / "token-count.js.LEGAL.txt",
            *sorted(modules.rglob("LICENSE*")),
        ]:
            if item.is_file() and item.resolve().is_relative_to(ROOT):
                print(
                    item.relative_to(ROOT),
                    item.read_text(errors="replace"),
                    sep="\n\n",
                    file=out,
                )


def emit(**values):
    print(json.dumps(values), flush=True)


class Expired(Exception):
    pass


class Bridge:
    def __init__(self, home=client.MAIN, send=emit, connect=client.Client):
        self.lock = threading.RLock()
        self.home, self.send, self.connect = home, send, connect
        self.clients = {}
        self.key = None
        self.api = None
        self.scope = None
        self.selected = None
        self.armed = False
        self.cached = None
        self.fetched = 0
        self.keys = ["copy", "run", "next", "edit", "reset"]

    def account(self):
        try:
            config = json.loads((self.home / ".connection.json").read_text())
            session, key = config["session"], config["key"]
        except (KeyError, OSError, ValueError):
            session, key = "", ""
        if self.key != key:
            if self.api:
                self.api.http.close()
                self.send(clear=True)
                self.armed = False
            self.cached = self.selected = self.scope = None
            self.api = self.connect(key) if key else None
            self.key = key
        return session

    def issue(self):
        with self.lock:
            token = secrets.token_urlsafe(32)
            if len(self.clients) >= 8:
                self.clients.pop(next(iter(self.clients)))
            self.clients[token] = (self.account(), time.monotonic())
            return token

    def fetch(self, sid, force=False):
        if not sid:
            return {
                "session": "",
                "status": "Standing by",
                "recent": [],
                "problem": {"number": 1, "questions": 0},
                "response": {},
                "question_at": "",
                "examples": [],
                "revision": "",
            }
        now = time.monotonic()
        if force or self.cached is None or now - self.fetched >= 0.18:
            data = self.api.request("panel")
            if data["session"] != sid or self.account() != sid:
                raise Expired()
            scope = (sid, data["problem"]["number"])
            if self.scope and self.scope != scope:
                self.send(clear=True)
                self.armed = False
                self.selected = None
            self.scope = scope
            self.cached = data
            self.fetched = time.monotonic()
        return self.cached

    def operate(self, action, token=None, info=None):
        with self.lock:
            if token is not None and token not in self.clients:
                raise Expired()
            sid = self.account()
            now = time.monotonic()
            if token is not None:
                owner, seen = self.clients[token]
                if (owner and owner != sid) or now - seen > 1800:
                    del self.clients[token]
                    raise Expired()
                self.clients[token] = sid, now
            state = self.fetch(sid, force=action != "view")
            if action == "view":
                return {**state, "companion": True, "keys": self.keys}
            if not sid:
                return "No active recording"
            if action == "reset":
                if (
                    info["session"] != sid
                    or info["number"] != state["problem"]["number"]
                ):
                    return False
                self.api.request("reset", {"number": info["number"]})
                self.cached = None
                self.send(clear=True)
                return True
            revision = state["revision"]
            if info is None:
                index = (
                    self.selected[1]
                    if self.selected and self.selected[0] == revision
                    else 0
                )
            else:
                if info["revision"] != revision:
                    return "Example changed"
                index = info["index"]
            if (
                not revision
                or type(index) is not int
                or not 0 <= index < len(state["examples"])
            ):
                return "No complete example"
            sample = state["examples"][index]
            self.selected = (revision, index)
            if action == "select":
                return True
            if action == "copy":
                self.armed = True
                self.send(copy=sample["code"], slips=state.get("mode") != "real")
                return "Copied"
            if action == "run":
                if not sample["allowed"]:
                    return "Select Allow Mac on Strix"
                nonce = secrets.token_hex(16)
                self.api.request(
                    "execute", {"id": nonce, "revision": revision, "index": index}
                )
                self.cached = None
                return {"pending": nonce}
            raise ValueError("Unknown action")

    def watch_problem(self, finished):
        # A shortcut-only user may have no open browser. Still discard the local
        # edit plan when the Strix user resets or the session ends.
        while not finished.wait(0.5):
            if not self.armed:
                continue
            try:
                self.operate("view")
            except UNAVAILABLE + (Expired,):
                with self.lock:
                    self.armed = False
                    self.send(clear=True)

    def execute(self, token=None, info=None):
        result = self.operate("run", token, info)
        if not isinstance(result, dict):
            return result
        end = time.monotonic() + 3.5
        while time.monotonic() < end:
            time.sleep(0.1)
            data = self.operate("view", token)
            receipt = data.get("receipt", {})
            if receipt.get("id") == result["pending"]:
                return receipt["result"]
            if not data["session"]:
                return "Recording stopped"
        return "Check the Strix terminal"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, value=None, mime="application/json"):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy", "frame-ancestors 'none'; form-action 'none'"
        )
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path[1:] if self.path != "/" else "index.html"
        if (
            self.headers.get("Host") != self.server.host
            or path not in self.server.paths
        ):
            return self.reply(404)
        self.reply(
            200,
            (self.server.root / path).read_bytes(),
            mimetypes.guess_type(path)[0] or "application/octet-stream",
        )

    def do_POST(self):
        action = self.path[1:]
        token = self.headers.get("X-Desk-View", "")
        if (
            self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Transfer-Encoding")
            or action not in ("view", "select", "copy", "run", "reset")
            or not re.fullmatch("[A-Za-z0-9_-]{43}", token)
        ):
            return self.reply(403)
        try:
            length = int(self.headers["Content-Length"])
            if not 2 <= length <= 512:
                return self.reply(400)
            info = json.loads(self.rfile.read(length))
            if not isinstance(info, dict):
                return self.reply(400)
        except (TypeError, ValueError):
            return self.reply(400)
        try:
            bridge = self.server.bridge
            result = (
                bridge.execute(token, info)
                if action == "run"
                else bridge.operate(action, token, info)
            )
        except Expired:
            return self.reply(410)
        except UNAVAILABLE + (TypeError,):
            return self.reply(503)
        self.reply(200, result)


class LocalServer(ThreadingHTTPServer):
    def __init__(self, bridge, root=ROOT):
        self.bridge = bridge
        self.root = root
        self.paths = assets(root)
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)

    def url(self):
        return "http://" + self.host + "/#" + self.bridge.issue()

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(5)
        return request, address

    def handle_error(self, request, client_address):
        # A browser that closed a page during an update needs no retry.
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, client_address)


def main():
    os.umask(0o077)
    bridge = Bridge()
    with LocalServer(bridge) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        finished = threading.Event()
        threading.Thread(
            target=bridge.watch_problem, args=(finished,), daemon=True
        ).start()
        try:
            for line in sys.stdin:
                action = line.strip()
                try:
                    if action in ("browser", "overlay"):
                        emit(show=action, url=server.url())
                    elif action in ("copy", "run"):
                        emit(
                            message=bridge.execute()
                            if action == "run"
                            else bridge.operate("copy")
                        )
                    elif action.startswith("keys "):
                        bridge.keys = action.split()[1:]
                    elif action == "expire":
                        with bridge.lock:
                            bridge.clients.clear()
                            bridge.armed = False
                            bridge.send(clear=True)
                            bridge.cached = None
                            bridge.selected = None
                except UNAVAILABLE + (Expired,):
                    emit(message="Check the active connection")
        finally:
            finished.set()
            server.shutdown()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--pack":
        pack(Path(sys.argv[2]))
    else:
        main()
