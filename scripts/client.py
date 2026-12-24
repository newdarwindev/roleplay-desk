"""Small HTTPS client shared by the recorder, the operator CLI and release tests."""

import http.client
import json
import os
import secrets
import socket
import ssl
import sys
import time
from pathlib import Path

HOST = "roleplay-desk.local"
PORT = 47652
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

    def request(self, path, data=None):
        headers = {
            "X-Roleplay": "1",
            "X-Sequence": str(self.number),
            "X-Cursor": str(self.cursor),
        }
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
        else:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data or {}).encode()
        for attempt in range(3):
            try:
                if path == "health":
                    self.http.request("GET", "/v1/health")
                else:
                    self.http.request("POST", "/v1/" + path, body=data, headers=headers)
                response = self.http.getresponse()
                result = json.loads(response.read())
                if response.status != 200:
                    raise Unavailable(result.get("error", "HTTP request failed"))
                return result
            except (ssl.SSLCertVerificationError, Unavailable):
                self.http.close()
                raise
            except (OSError, http.client.HTTPException):
                self.http.close()
                if attempt == 2 or path == "stop":
                    raise
                print("reconnecting", file=sys.stderr, flush=True)
                time.sleep(0.2 * (attempt + 1))

    def start(self, sid):
        reply = self.request(
            "sessions", {"session": sid, "request_id": secrets.token_urlsafe(32)}
        )
        self.key = reply["key"]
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
            self.http.close()

    def answer(self, question, text, phase):
        return self.request(
            "answer", {"question": question, "text": text, "phase": phase}
        )


def operate(args, lines, home=MAIN):
    action = args[0]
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
    state = json.loads(connection.read_text())
    client = Client(state["key"])
    if action == "context":
        return client.request("context")
    if state["session"] != args[1]:
        raise ValueError("Session changed")
    if len(args) < 3 and action == "stream":
        raise ValueError("Missing question timestamp")
    question = args[2] if len(args) > 2 else client.request("context")["question_at"]
    if action == "answer":
        return client.answer(question, lines.read().strip(), "ready")
    parts = []
    client.answer(question, "", "waiting")
    for line in lines:
        if line.strip() == ".":
            return client.answer(question, "\n".join(parts), "ready")
        if line.strip():
            parts.append(line.strip())
            client.answer(question, "\n".join(parts), "streaming")
    client.answer(question, "\n".join(parts), "interrupted")
    raise ValueError("Stream ended early")


if __name__ == "__main__":
    try:
        print(json.dumps(operate(sys.argv[1:], sys.stdin), ensure_ascii=False))
    except (
        OSError,
        ValueError,
        IndexError,
        KeyError,
        Unavailable,
        http.client.HTTPException,
    ) as exc:
        raise SystemExit("Desk unavailable: " + str(exc)) from exc
