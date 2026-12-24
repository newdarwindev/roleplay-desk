"""Pair a browser with one Mac without giving the page a recording credential.

All mutations happen under Controller.lock. A browser can read the same panel
as its owning Mac. Its few button actions are resolved by that Mac, exactly as
for the floating panel. No audio, browser tokens, or commands go to disk.
"""

import re
import secrets
import threading
import time
from dataclasses import dataclass, field

HOST = "roleplay-desk.local:47652"
ORIGIN = "https://" + HOST
KEY = re.compile(r"[A-Za-z0-9_-]{43}")
BUTTONS = {"copy", "select", "run", "reset"}
ROUTES = {"/desk/" + name for name in BUTTONS | {"claim", "view", "close"}}
MAC_KEYS = BUTTONS | {"next", "edit", "browser", "overlay"}
MAX_MACS = 16
MAX_TABS = 8
START_WINDOW = 90
MAC_TIMEOUT = 20
TAB_TIMEOUT = 1800


class Expired(Exception):
    pass


def check(condition):
    if not condition:
        raise ValueError("Invalid browser request")


def key():
    return secrets.token_urlsafe(32)


@dataclass
class Command:
    message: dict
    expires: float
    ready: threading.Event = field(default_factory=threading.Event)
    result: object = None
    sent: bool = False

    def finish(self, result):
        self.result = result
        self.ready.set()


@dataclass
class Pair:
    sid: str
    keys: list
    updated: float
    invitations: dict = field(default_factory=dict)
    tabs: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)

    def expire(self, now):
        for links in (self.invitations, self.tabs):
            for token, expiry in list(links.items()):
                if expiry <= now:
                    del links[token]
        for uid, command in list(self.pending.items()):
            if command.expires <= now:
                command.finish("Timed out")
                del self.pending[uid]

    def close(self):
        for command in self.pending.values():
            command.finish("View ended")


class BrowserViews:
    def __init__(self, clock=time.monotonic):
        self.pairs = {}
        self.clock = clock

    def expire(self, current):
        now = self.clock()
        for owner, pair in list(self.pairs.items()):
            pair.expire(now)
            if (
                (pair.sid and pair.sid != current)
                or now - pair.updated > MAC_TIMEOUT
                or not (pair.invitations or pair.tabs)
            ):
                pair.close()
                del self.pairs[owner]

    def native(self, sid, data):
        """sid is supplied only after the controller has authenticated the Mac."""
        now = self.clock()
        check(isinstance(data, dict))
        owner, action = data["owner"], data["action"]
        check(KEY.fullmatch(owner))
        pair = self.pairs.get(owner)
        if pair and pair.sid and pair.sid != sid:
            raise Expired()
        if action == "open":
            keys = data["keys"]
            check(isinstance(keys, list) and len(keys) <= 10 and set(keys) <= MAC_KEYS)
            if not pair:
                check(len(self.pairs) < MAX_MACS)
                pair = self.pairs[owner] = Pair(sid, keys, now)
            pair.sid = sid
            pair.updated = now
            pair.keys = keys
            while len(pair.invitations) + len(pair.tabs) >= MAX_TABS:
                oldest = pair.invitations or pair.tabs
                del oldest[next(iter(oldest))]
            invitation = key()
            pair.invitations[invitation] = now + START_WINDOW
            return {"invitation": invitation}
        check(action in {"poll", "close"})
        if action == "close" or not pair:
            if pair:
                self.pairs.pop(owner).close()
            return {"alive": False, "commands": []}

        # An idle view may follow the first take of its own Mac only. No
        # anonymous request can bind it to another participant's active take.
        pair.sid = sid
        pair.updated = now
        replies = data.get("results", {})
        check(isinstance(replies, dict) and len(replies) <= 12)
        for uid, value in replies.items():
            check(type(value) is bool or isinstance(value, str) and len(value) <= 120)
            command = pair.pending.pop(uid, None)
            if command:
                command.finish(value)
        commands = []
        for command in pair.pending.values():
            if not command.sent:
                commands.append(command.message)
                command.sent = True
        return {"alive": True, "commands": commands}

    def page(self, route, token, data, snapshot):
        """Only the page's fixed button actions and a read-only snapshot are exposed."""
        now = self.clock()
        check(isinstance(data, dict))
        if not KEY.fullmatch(token):
            raise Expired()
        if route == "/desk/claim":
            for pair in self.pairs.values():
                if pair.invitations.pop(token, None) is not None:
                    access = key()
                    pair.tabs[access] = now + TAB_TIMEOUT
                    return {"view": access}
            raise Expired()
        pair = next((item for item in self.pairs.values() if token in item.tabs), None)
        if not pair:
            raise Expired()
        if route == "/desk/close":
            del pair.tabs[token]
            return True
        pair.tabs[token] = now + TAB_TIMEOUT
        if route == "/desk/view":
            state = (
                snapshot(pair.sid)
                if pair.sid
                else {
                    "session": "",
                    "status": "Standing by",
                    "question_at": "",
                    "response": {},
                    "recent": [],
                    "problem": {"number": 1, "questions": 0},
                    "examples": [],
                    "revision": "",
                }
            )
            return {**state, "companion": True, "keys": pair.keys}
        name = route.removeprefix("/desk/")
        check(name in BUTTONS and pair.sid and len(pair.pending) < 12)
        if name == "reset":
            check(set(data) == {"session", "number"} and data["session"] == pair.sid)
            check(type(data["number"]) is int and data["number"] > 0)
        else:
            check(set(data) == {"revision", "index"})
            check(re.fullmatch("[0-9a-f]{64}", data["revision"]))
            check(type(data["index"]) is int and 0 <= data["index"] < 100)
        uid = key()
        message = {"id": uid, "session": pair.sid, "action": name, "info": data}
        command = pair.pending[uid] = Command(message, now + 5)
        return command
