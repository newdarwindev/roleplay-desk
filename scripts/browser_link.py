"""The native Mac side of the Strix-hosted panel. No recording keys in URLs."""

import http.client
import re
import secrets
import threading
import time

if __package__:
    from . import client
else:
    import client

ORIGIN = f"https://{client.HOST}:{client.PORT}"
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    http.client.HTTPException,
    client.Unavailable,
)


class BrowserLink:
    def __init__(self, bridge, connect=client.Client):
        self.bridge = bridge
        self.connect = connect
        self.owner = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.online = threading.Event()
        self.results = {}
        self.api = None
        self.sid = ""
        self.last = 0

    def send(self, action):
        # Dedicated connection for native button acknowledgments. A stalled
        # browser or network never holds the recorder's audio connection.
        with self.bridge.lock:
            sid = self.bridge.account()
            bearer = self.bridge.key
            keys = self.bridge.keys
        if self.api is None or self.sid != sid:
            if self.api:
                self.api.http.close()
            if self.sid:
                self.clear()
                if action != "open":
                    return {"alive": False, "commands": []}
            self.api = self.connect(bearer or "")
            self.sid = sid
        data = {"action": action, "owner": self.owner}
        if action == "open":
            data["keys"] = keys
        else:
            data["results"] = self.results
        response = self.api.request("browser", data)
        self.last = time.monotonic()
        return response

    def url(self):
        with self.lock:
            token = self.send("open")["invitation"]
            if not re.fullmatch("[A-Za-z0-9_-]{43}", token):
                raise ValueError("Invalid invitation")
            self.online.set()
            return ORIGIN + "/#" + token

    def clear(self):
        self.online.clear()
        self.results = {}
        self.sid = ""
        self.owner = secrets.token_urlsafe(32)
        if self.api:
            self.api.http.close()
        self.api = None

    def expire(self):
        with self.lock:
            self.clear()

    def respond(self, command):
        action, info = command["action"], command["info"]
        if action not in ("select", "copy", "run", "reset"):
            return "Unavailable"
        with self.bridge.lock:
            if (
                not self.sid
                or self.bridge.account() != self.sid
                or command["session"] != self.sid
            ):
                return "View ended"
            # The browser never supplies code or clipboard contents. The same
            # index, revision and run-permission checks as the native buttons
            # resolve the reference against the current Strix example.
            if action == "run":
                return self.bridge.execute(info=info)
            return self.bridge.operate(action, info=info)

    def poll(self):
        with self.lock:
            if not self.online.is_set():
                return
            data = self.send("poll")
            if not data["alive"]:
                self.clear()
                return
            self.results = {}
            for command in data["commands"]:
                try:
                    result = self.respond(command)
                except ERRORS:
                    result = "Check the active connection"
                self.results[command["id"]] = result

    def watch(self, finished):
        while not finished.is_set():
            if not self.online.wait(0.5):
                continue
            try:
                self.poll()
            except ERRORS:
                if time.monotonic() - self.last > 20:
                    self.expire()
            # Flush results immediately. Only a paired view needs a poller.
            if not self.results:
                finished.wait(0.28 if self.sid else 0.9)
