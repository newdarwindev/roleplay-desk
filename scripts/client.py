"""Small HTTPS client shared by the recorder, the operator CLI and release tests."""

import contextlib
import http.client
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

HOST = "roleplay-desk.local"
PORT = 47652
MAX_WIRE_AUDIO = 128 * 1024
MAX_PCM_AUDIO = 512 * 1024
# The server rejects these requests before accepting the batch. Wait on
# the sending thread while capture fills its bounded queue.
BUSY_DELAYS = (0.1, 0.2, 0.4, 0.8) + (1.0,) * 6
MAIN = Path.home() / "Movies/Roleplay Desk"
ROOT = Path(__file__).resolve().parents[1]


def trust():
    candidates = (
        ROOT / "server.pem",
        ROOT / "build/server.pem",
        Path.home() / "Applications/Roleplay Desk.app/Contents/Resources/server.pem",
    )
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "Install the release or supply its public server.pem in build/"
    )


def write_private(path, data):
    temporary = path.with_name(f".{path.name}-{os.getpid()}")
    with os.fdopen(
        os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as file:
        json.dump(data, file)
    temporary.replace(path)


class Unavailable(RuntimeError):
    pass


class LANConnection(http.client.HTTPSConnection):
    """Bonjour publishes an IPv4 address. Don't wait for a missing IPv6 record."""

    def __init__(self, host, port, *, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self.tls = context

    def connect(self):
        address = socket.getaddrinfo(
            self.host, self.port, socket.AF_INET, socket.SOCK_STREAM
        )[0][4]
        sock = socket.create_connection(address, timeout=self.timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock = self.tls.wrap_socket(sock, server_hostname=self.host)
        except OSError:
            sock.close()
            raise


class Client:
    def __init__(self, key="", certificate=None, *, host=HOST, port=PORT):
        ctx = ssl.create_default_context(cafile=str(certificate or trust()))
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.http = LANConnection(host, port, timeout=8, context=ctx)
        self.key = key
        self.cursor = 0
        self.number = 0
        self.headers = {"X-Retries": "0"}
        self.audio_deflate = False

    def request(self, path, data=None):
        headers = {
            "X-Roleplay": "1",
            "X-Sequence": str(self.number),
            "X-Cursor": str(self.cursor),
            **self.headers,
        }
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
            if path == "audio":
                # Encode once before retries so the same sequence always
                # carries the same PCM. Keep empty caption polls unencoded.
                if len(data) > MAX_PCM_AUDIO:
                    raise ValueError("Audio exceeds the decoded batch limit")
                if self.audio_deflate and data:
                    packed = zlib.compress(data, 1)
                    if len(packed) < len(data):
                        headers["Content-Encoding"] = "deflate"
                        data = packed
                if len(data) > MAX_WIRE_AUDIO:
                    raise ValueError("Audio exceeds the wire batch limit")
        else:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data or {}).encode()
        reconnects = waits = 0
        while True:
            try:
                start = time.monotonic()
                if path == "health":
                    self.http.request("GET", "/v1/health")
                else:
                    self.http.request("POST", "/v1/" + path, body=data, headers=headers)
                response = self.http.getresponse()
                result = json.loads(response.read())
                if response.status == 200:
                    self.headers["X-Rtt-Ms"] = str(
                        round(1000 * (time.monotonic() - start))
                    )
                    return result
                detail = result.get("error", "HTTP request failed")
                if response.status != 503:
                    raise Unavailable(detail)
                if path == "sessions" and detail == "Display not ready" and not waits:
                    delay, note = 0.25, "waiting for display"
                elif (
                    path == "audio"
                    and detail == "Recognizer busy"
                    and waits < len(BUSY_DELAYS)
                ):
                    delay, note = BUSY_DELAYS[waits], "waiting for recognizer"
                else:
                    raise Unavailable(detail)
                waits += 1
                self.http.close()
            except (ssl.SSLCertVerificationError, Unavailable):
                self.http.close()
                raise
            except (OSError, http.client.HTTPException):
                self.http.close()
                if reconnects >= 2 or path == "stop":
                    raise
                reconnects += 1
                delay, note = 0.2 * reconnects, "reconnecting"
            self.headers["X-Retries"] = str(int(self.headers["X-Retries"]) + 1)
            headers["X-Retries"] = self.headers["X-Retries"]
            print(note, file=sys.stderr, flush=True)
            time.sleep(delay)

    def start(self, sid):
        reply = self.request(
            "sessions", {"session": sid, "request_id": secrets.token_urlsafe(32)}
        )
        self.key = reply["key"]
        self.number = self.cursor = 0
        # A controller from 1.1.1 or earlier accepts only raw audio.
        self.audio_deflate = reply.get("audio_deflate") is True
        return {"session": sid, "key": self.key}

    def audio(self, batch):
        reply = self.request("audio", batch)
        if reply["next"] != self.number + 1:
            raise Unavailable("Missing audio acknowledgement")
        self.cursor = reply["cursor"]
        self.number = reply["next"]
        return reply["events"]

    def stop(self):
        try:
            self.http.timeout = 24
            if self.http.sock:
                self.http.sock.settimeout(24)
            return self.request("stop")
        finally:
            self.key = ""
            self.audio_deflate = False
            self.http.close()

    def report(self, job, phase, size=0):
        return self.request("activity", {"job": job, "phase": phase, "size": size})

    def answer(self, question, text, phase, origin="codex"):
        return self.request(
            "answer",
            {"question": question, "text": text, "phase": phase, "origin": origin},
        )


def snapshot(client, state, home):
    """Fetch a fresh still from the menu bar app. Only its preview goes to the panel."""
    path = home / state["session"] / "latest.png"
    previous = path.stat().st_mtime_ns if path.exists() else None
    client.report("screenshot", "busy")
    try:
        temp = home / (".command-" + str(os.getpid()))
        temp.write_text("snapshot\n")
        temp.replace(home / "command")
        deadline = time.monotonic() + 6
        while not path.is_file() or previous == path.stat().st_mtime_ns:
            if time.monotonic() > deadline:
                raise ValueError("No fresh screenshot from this recording")
            time.sleep(0.05)
        with tempfile.TemporaryDirectory() as tmp:
            small = Path(tmp) / "preview.jpg"
            for width in (900, 640, 420):
                subprocess.run(
                    [
                        "/usr/bin/sips",
                        "-Z",
                        str(width),
                        "-s",
                        "format",
                        "jpeg",
                        "-s",
                        "formatOptions",
                        "66",
                        str(path),
                        "--out",
                        str(small),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    timeout=5,
                )
                if small.stat().st_size <= 128 * 1024:
                    break
            data = small.read_bytes()
        result = client.request("preview", data)
        client.report("screenshot", "done", len(data))
        return {"file": str(path), "frame": result["frame"], "preview_bytes": len(data)}
    except Exception:
        client.report("screenshot", "error")
        raise


def follow(action, sid=None, home=MAIN):
    """An attached reader follows one recorder, a delivery operator one export."""
    delivery = action == "delivery"
    link = home / (".delivery.json" if delivery else ".connection.json")
    if delivery and not sid:
        raise ValueError("Delivery requires a session ID")
    if not sid and not link.exists():
        print("Waiting for the next recording", flush=True)
        while not link.exists():
            time.sleep(0.2)
    state = json.loads(link.read_text())
    if sid and state["session"] != sid:
        raise ValueError("Session changed")
    sid = state["session"]
    folder = home / sid
    log = folder / "captions.jsonl"
    receipt = folder / "check.json"
    client = Client(state["key"])
    info = {"role": "upload" if delivery else "codex", "client": secrets.token_hex(8)}
    cursor = 0
    last = None

    def display():
        nonlocal cursor
        if delivery or not log.is_file():
            return
        with log.open("rb") as journal:
            journal.seek(cursor)
            lines = []
            for line in journal:
                if not line.endswith(b"\n"):
                    break
                lines.append(line.decode())
            for line in lines if cursor else lines[-12:]:
                print(line, end="", flush=True)
            cursor += sum(len(line.encode()) for line in lines)

    try:
        while link.exists() and json.loads(link.read_text()) == state:
            display()
            if (
                delivery
                and receipt.is_file()
                and json.loads(receipt.read_text()).get("phase") == "passed"
            ):
                break
            if last is None or time.monotonic() - last >= 3:
                try:
                    client.request("presence", {**info, "online": True})
                except Unavailable:
                    if not link.exists():
                        break
                    raise
                if last is None:
                    print(f"Connected {info['role']} · {sid}", flush=True)
                last = time.monotonic()
            time.sleep(0.18)
        display()
    finally:
        with contextlib.suppress(Unavailable, OSError, http.client.HTTPException):
            client.request("presence", {**info, "online": False})
        client.http.close()
    return {"session": sid, "online": False}


def operate(args, lines, home=MAIN):
    action = args[0]
    if action in ("listen", "delivery"):
        return follow(action, args[1] if len(args) > 1 else None, home)
    if action == "health":
        return Client().request("health")
    connection = home / ".connection.json"
    if action == "context" and not connection.is_file():
        last = home / ".last-context.json"
        if last.exists():
            return json.loads(last.read_text())
        return {
            "session": "",
            "status": "Standing by",
            "response": {},
            "recent": [],
            "question_at": "",
        }
    if action == "activity" and not connection.is_file():
        connection = home / ".delivery.json"
    state = json.loads(connection.read_text())
    client = Client(state["key"])
    if action == "context":
        return client.request("context")
    if action == "snapshot":
        return snapshot(client, state, home)
    if state["session"] != args[1]:
        raise ValueError("Session changed")
    if action == "problem":
        return client.request("problem")
    if action == "reset":
        ctx = client.request("context")
        payload = {"number": ctx["problem"]["number"]}
        if len(args) > 2:
            payload["question"] = args[2]
        return client.request("reset", payload)
    if action == "profile":
        return client.request("profile", json.load(lines))
    if action == "activity":
        return client.report(args[2], args[3], int(args[4]) if len(args) > 4 else 0)
    if len(args) < 3 and action == "stream":
        raise ValueError("Missing question timestamp")
    question = args[2] if len(args) > 2 else client.request("context")["question_at"]
    if action in ("answer", "example"):
        return client.answer(
            question,
            lines.read().strip(),
            "ready",
            "mock" if action == "example" else "codex",
        )
    parts = []
    client.answer(question, "", "waiting")
    for line in lines:
        if line.strip() == ".":
            return client.answer(question, "\n".join(parts), "ready")
        if parts or line.strip():
            parts.append(line.rstrip("\r\n"))
            client.answer(question, "\n".join(parts), "streaming")
    client.answer(question, "\n".join(parts), "interrupted")
    raise ValueError("Stream ended early")


if __name__ == "__main__":
    try:
        print(json.dumps(operate(sys.argv[1:], sys.stdin), ensure_ascii=False))
    except KeyboardInterrupt:
        raise SystemExit(0) from None
    except (
        OSError,
        ValueError,
        IndexError,
        KeyError,
        Unavailable,
        http.client.HTTPException,
    ) as exc:
        raise SystemExit("Desk unavailable: " + str(exc)) from exc
