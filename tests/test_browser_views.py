"""Exercise invitation, detach and command lifetimes without opening any port."""

import unittest

from src.browser_views import (
    MAC_TIMEOUT,
    MAX_TABS,
    START_WINDOW,
    BrowserViews,
    Expired,
    key,
)


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.hub = BrowserViews(clock=lambda: self.now)
        self.request = {"owner": key(), "action": "open", "keys": ["run", "copy"]}
        self.ref = {"revision": "a" * 64, "index": 0}

    def open(self, sid="demo"):
        return self.hub.native(sid, self.request)["invitation"]

    def act(self, name, token, data=None):
        return self.hub.page(
            "/desk/" + name, token, data or {}, lambda sid: {"session": sid}
        )

    def claim(self):
        return self.act("claim", self.open())["view"]

    def test_unclaimed_invitation_and_inactive_mac_expire(self):
        token = self.open()
        self.now += START_WINDOW
        self.hub.expire("demo")
        with self.assertRaises(Expired):
            self.act("claim", token)
        access = self.claim()
        self.assertEqual(self.act("view", access)["session"], "demo")
        self.now += MAC_TIMEOUT + 1
        self.hub.expire("demo")
        with self.assertRaises(Expired):
            self.act("view", access)

    def test_tickets_are_distinct_from_tab_and_native_credentials(self):
        invitation = self.open()
        access = self.act("claim", invitation)["view"]
        self.assertEqual(len({invitation, access, self.request["owner"]}), 3)
        for invalid in [self.request["owner"], invitation, key(), ""]:
            with self.assertRaises(Expired):
                self.act("view", invalid)
        with self.assertRaises(Expired):
            self.hub.native("", self.request)
        with self.assertRaises(Expired):
            self.hub.native("other", self.request)
        self.hub.expire("other")
        with self.assertRaises(Expired):
            self.act("view", access)

    def test_command_only_reaches_its_paired_mac_once(self):
        access = self.claim()
        command = self.act("run", access, self.ref)
        poll = {"action": "poll", "owner": self.request["owner"]}
        self.assertFalse(self.hub.native("demo", {**poll, "owner": key()})["alive"])
        first = self.hub.native("demo", poll)["commands"]
        self.assertEqual(first, [command.message])
        self.assertFalse(self.hub.native("demo", poll)["commands"])
        self.hub.native(
            "demo", {**poll, "results": {first[0]["id"]: "Opened on Strix"}}
        )
        self.assertTrue(command.ready.is_set())
        self.assertEqual(command.result, "Opened on Strix")
        pending = self.act("copy", access, self.ref)
        self.hub.expire("")
        self.assertEqual(pending.result, "View ended")

    def test_closed_and_evicted_tabs_cannot_read_another_session(self):
        first = self.claim()
        for _ in range(MAX_TABS):
            latest = self.claim()
        with self.assertRaises(Expired):
            self.act("view", first)
        self.assertTrue(self.act("close", latest))
        with self.assertRaises(Expired):
            self.act("view", latest)
        self.assertTrue(self.hub.pairs)
        self.hub.native("demo", {**self.request, "action": "close"})
        self.assertFalse(self.hub.pairs)

    def test_no_button_accepts_source_code_or_unknown_commands(self):
        access = self.claim()
        for action, data in [
            ("audio", {}),
            ("run", {**self.ref, "extra": "program"}),
            ("copy", {**self.ref, "index": False}),
            ("reset", {"session": "another", "number": 2}),
            ("select", {**self.ref, "revision": ""}),
        ]:
            with self.assertRaises(ValueError):
                self.act(action, access, data)
        command = self.act("copy", access, self.ref)
        self.now += 6
        self.hub.expire("demo")
        self.assertEqual(command.result, "Timed out")
