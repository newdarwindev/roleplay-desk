"""Opt-in session-awake lifecycle tests with fictional desktop API handles."""

import io
import json
import os
import subprocess
import threading
import time
import unittest
from unittest.mock import Mock, patch

from src import service, session_awake


class FakeBackend:
    def __init__(self, *, system_error=None, display_error=None):
        self.system_error = system_error
        self.display_error = display_error
        self.events = []
        self.lock = threading.Lock()

    def acquire_system(self):
        with self.lock:
            self.events.append(("acquire", "system"))
        if self.system_error:
            raise self.system_error
        return "fictional-system-fd"

    def acquire_display(self):
        with self.lock:
            self.events.append(("acquire", "display"))
        if self.display_error:
            raise self.display_error
        return "fictional-display-cookie"

    def release_system(self, handle):
        with self.lock:
            self.events.append(("release", "system", handle))

    def release_display(self, handle):
        with self.lock:
            self.events.append(("release", "display", handle))

    def release(self):
        try:
            self.release_display("fictional-display-cookie")
        finally:
            self.release_system("fictional-system-fd")


class FakeVariant:
    def __init__(self, signature, value):
        self.signature = signature
        self.value = value

    def unpack(self):
        return self.value


class FakeFDList:
    def __init__(self, descriptor):
        self.descriptor = descriptor

    def get(self, _handle):
        return os.dup(self.descriptor)


class FakeBus:
    def __init__(self, system_fd=None, *, owners=None):
        self.system_fd = system_fd
        self.owners = {"org.xfce.ScreenSaver": ":1.42"} if owners is None else owners
        self.calls = []
        self.closed = False

    def call_with_unix_fd_list_sync(self, *args):
        self.calls.append(args)
        return FakeVariant("(h)", (4,)), FakeFDList(self.system_fd)

    def call_sync(self, *args):
        self.calls.append(args)
        if args[3] == "GetNameOwner":
            name = args[4].unpack()[0]
            if name not in self.owners:
                raise OSError("No owner")
            return FakeVariant("(s)", (self.owners[name],))
        if args[3] == "Inhibit":
            return FakeVariant("(u)", (37,))
        return FakeVariant("()", ())

    def close_sync(self, _cancellable):
        self.closed = True


class FakeGio:
    class DBusConnectionFlags:
        AUTHENTICATION_CLIENT = 1
        MESSAGE_BUS_CONNECTION = 2

    class DBusCallFlags:
        NONE = "none"
        NO_AUTO_START = "no-auto-start"

    def __init__(self, system, session):
        self.buses = {"system": system, "session": session}
        self.addresses = []
        self.DBusConnection = self

    def new_for_address_sync(self, address, flags, observer, cancellable):
        del flags, observer, cancellable
        self.addresses.append(address)
        return self.buses["system" if address.startswith("system:") else "session"]


class FakeGLib:
    class VariantType:
        def __init__(self, signature):
            self.signature = signature

        @classmethod
        def new(cls, signature):
            return cls(signature)

    Variant = FakeVariant


class GioBackendTest(unittest.TestCase):
    def test_system_sleep_fd_and_screensaver_cookie_are_scoped_to_dbus(self):
        read_fd, write_fd = os.pipe()
        os.close(write_fd)
        self.addCleanup(os.close, read_fd)
        system, session = FakeBus(read_fd), FakeBus()
        gio = FakeGio(system, session)
        backend = session_awake.GioBackend(
            gio, FakeGLib, system_address="system:test", session_address="session:test"
        )
        descriptor = backend.acquire_system()
        cookie = backend.acquire_display()
        self.assertEqual(len(system.calls), 1)
        self.assertEqual(system.calls[0][3], "Inhibit")
        self.assertEqual(system.calls[0][4].signature, "(ssss)")
        self.assertEqual(system.calls[0][4].value[0], "idle:sleep")
        self.assertEqual(session.calls[0][3], "GetNameOwner")
        target = (":1.42", "/org/xfce/ScreenSaver", "org.xfce.ScreenSaver")
        self.assertEqual(session.calls[1][:4], (*target, "Inhibit"))
        self.assertEqual(
            session.calls[1][4].value, ("Roleplay Desk", "Active interview session")
        )
        self.assertEqual(cookie, 37)
        backend.close_display()
        self.assertEqual(session.calls[2][:4], (*target, "UnInhibit"))
        self.assertEqual(session.calls[2][4].value, (37,))
        self.assertTrue(all(call[6] == "no-auto-start" for call in session.calls))
        backend.release()
        self.assertTrue(session.closed)
        self.assertTrue(system.closed)
        with self.assertRaises(OSError):
            os.fstat(descriptor)

    def test_uses_existing_freedesktop_alias_when_xfce_name_is_absent(self):
        name = "org.freedesktop.ScreenSaver"
        session = FakeBus(owners={name: ":1.17"})
        backend = session_awake.GioBackend(FakeGio(None, session), FakeGLib)
        self.assertEqual(backend.acquire_display(), 37)
        session.owners[name] = ":1.23"
        backend.close_display()
        target = (":1.17", "/org/freedesktop/ScreenSaver", name)
        self.assertEqual(session.calls[-2][:4], (*target, "Inhibit"))
        self.assertEqual(session.calls[-1][:4], (*target, "UnInhibit"))
        self.assertTrue(session.closed)

    def test_missing_saver_does_not_start_a_new_desktop_process(self):
        session = FakeBus(owners={})
        backend = session_awake.GioBackend(FakeGio(None, session), FakeGLib)
        self.assertIsNone(backend.acquire_display())
        self.assertEqual([call[3] for call in session.calls], ["GetNameOwner"] * 2)
        self.assertTrue(session.closed)

    def test_timeout_does_not_request_two_cookies(self):
        class Timeout(FakeBus):
            def call_sync(self, *args):
                result = super().call_sync(*args)
                if args[3] == "Inhibit":
                    raise TimeoutError("fictional timeout")
                return result

        session = Timeout(
            owners={
                "org.xfce.ScreenSaver": ":1.2",
                "org.freedesktop.ScreenSaver": ":1.3",
            }
        )
        backend = session_awake.GioBackend(FakeGio(None, session), FakeGLib)
        self.assertIsNone(backend.acquire_display())
        self.assertEqual(
            [call[3] for call in session.calls], ["GetNameOwner", "Inhibit"]
        )
        self.assertTrue(session.closed)

    def test_failed_uninhibit_closes_private_session_connection(self):
        class BrokenUninhibit(FakeBus):
            def call_sync(self, *args):
                if args[3] == "UnInhibit":
                    raise TimeoutError("fictional timeout")
                return super().call_sync(*args)

        read_fd, write_fd = os.pipe()
        os.close(write_fd)
        self.addCleanup(os.close, read_fd)
        system, session = FakeBus(read_fd), BrokenUninhibit()
        gio = FakeGio(system, session)
        backend = session_awake.GioBackend(
            gio, FakeGLib, system_address="system:test", session_address="session:test"
        )
        backend.acquire_display()
        backend.close_display()
        self.assertTrue(session.closed)


class SessionAwakeTest(unittest.TestCase):
    def guard(self, backend, **kwargs):
        return session_awake.SessionAwake(
            enabled=True, platform="linux", desktop="XFCE", backend=backend, **kwargs
        )

    def test_default_is_off_and_environment_opt_in_is_exact(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(session_awake.from_environment().enabled)
        with patch.dict("os.environ", {"ROLEPLAY_DESK_KEEP_AWAKE": "true"}, clear=True):
            self.assertFalse(session_awake.from_environment().enabled)
        with patch.dict("os.environ", {"ROLEPLAY_DESK_KEEP_AWAKE": "1"}, clear=True):
            self.assertTrue(session_awake.from_environment().enabled)

    def test_service_environment_can_supply_xfce_and_session_bus_defaults(self):
        env = {"XDG_RUNTIME_DIR": "/run/user/4242"}
        self.assertEqual(
            session_awake._desktop_hint({"ROLEPLAY_DESK_AWAKE_DESKTOP": "XFCE"}),
            {"xfce"},
        )
        with patch("src.session_awake.os.getuid", return_value=4242):
            result = session_awake._bus_environment(env)
        self.assertEqual(
            result["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/user/4242/bus"
        )
        self.assertEqual(result["DISPLAY"], ":0")

    def test_only_linux_xfce_and_nonempty_active_session_are_eligible(self):
        backend = FakeBackend()
        guards = [
            session_awake.SessionAwake(
                enabled=False, platform="linux", desktop="XFCE", backend=backend
            ),
            session_awake.SessionAwake(
                enabled=True, platform="darwin", desktop="XFCE", backend=backend
            ),
            session_awake.SessionAwake(
                enabled=True, platform="linux", desktop="GNOME", backend=backend
            ),
        ]
        for guard in guards:
            self.assertFalse(guard.start("session-a"))
        self.assertFalse(self.guard(backend).start(""))
        self.assertEqual(backend.events, [])

    def test_start_is_idempotent_and_stop_is_bound_to_the_session(self):
        backend = FakeBackend()
        guard = self.guard(backend)
        self.assertTrue(guard.start("session-a"))
        self.assertTrue(guard.start("session-a"))
        self.assertFalse(guard.start("session-b"))
        self.assertFalse(guard.stop("session-b"))
        self.assertEqual(guard.active_session, "session-a")
        self.assertTrue(guard.stop("session-a"))
        self.assertFalse(guard.stop("session-a"))
        self.assertEqual(
            backend.events,
            [
                ("acquire", "system"),
                ("acquire", "display"),
                ("release", "display", "fictional-display-cookie"),
                ("release", "system", "fictional-system-fd"),
            ],
        )

    def test_partial_or_missing_desktop_apis_fail_open(self):
        display_only = FakeBackend(system_error=OSError("no login1 service"))
        guard = self.guard(display_only)
        self.assertTrue(guard.start("session-a"))
        self.assertEqual(guard.status["state"], "partial")
        self.assertEqual(guard.status["reason"], "partial-inhibitor-availability")
        self.assertTrue(guard.stop("session-a"))

        unavailable = FakeBackend(
            system_error=OSError("no login1 service"),
            display_error=OSError("no screensaver service"),
        )
        guard = self.guard(unavailable)
        self.assertFalse(guard.start("session-b"))
        self.assertIsNone(guard.active_session)
        self.assertFalse(guard.stop("session-b"))
        self.assertEqual(guard.status["state"], "unavailable")

    def test_concurrent_reentry_acquires_one_lease(self):
        backend = FakeBackend()
        guard = self.guard(backend)
        gate = threading.Barrier(8)
        results = []

        def start():
            gate.wait()
            results.append(guard.start("session-a"))

        threads = [threading.Thread(target=start) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(results, [True] * 8)
        self.assertEqual(backend.events.count(("acquire", "system")), 1)
        self.assertEqual(backend.events.count(("acquire", "display")), 1)
        guard.stop("session-a")

    def test_release_errors_do_not_leave_a_stale_session(self):
        class BrokenRelease(FakeBackend):
            def release_display(self, handle):
                raise OSError("display service closed")

            def release_system(self, handle):
                raise OSError("system service closed")

        guard = self.guard(BrokenRelease())
        self.assertTrue(guard.start("session-a"))
        self.assertTrue(guard.stop("session-a"))
        self.assertIsNone(guard.active_session)
        self.assertFalse(guard.stop("session-a"))


class HelperTest(unittest.TestCase):
    def launch(self, body, ready=True):
        child = Mock(stdout=io.StringIO(body))
        child.poll.return_value = None
        popen = Mock(return_value=child)
        guard = session_awake.SessionAwake(
            enabled=True, platform="linux", desktop="XFCE", popen=popen
        )
        with (
            patch.object(session_awake.Path, "is_file", return_value=True),
            patch.object(session_awake.os, "access", return_value=True),
            patch.object(
                session_awake.select,
                "select",
                return_value=([child.stdout] if ready else [], [], []),
            ),
        ):
            started = guard.start("fictional-session")
        self.assertNotIn("fictional-session", popen.call_args.args[0])
        return guard, child, started

    def test_lost_or_invalid_readiness_cleans_up_immediately(self):
        for body, ready in (("", False), ("{}", True), ("[]", True), ("invalid", True)):
            guard, child, started = self.launch(body, ready)
            self.assertFalse(started)
            self.assertEqual(guard.status["state"], "unavailable")
            child.terminate.assert_called_once()
            self.assertTrue(child.stdout.closed)

    def test_stop_reaps_a_stuck_helper_and_helper_death_clears_status(self):
        response = json.dumps({"system": True, "display": True})
        guard, child, started = self.launch(response)
        self.assertTrue(started)
        self.assertEqual(guard.status["state"], "active")
        child.wait.side_effect = [subprocess.TimeoutExpired("fictional", 2), 0]
        self.assertTrue(guard.stop("fictional-session"))
        child.kill.assert_called_once()
        self.assertTrue(child.stdout.closed)
        guard, child, started = self.launch(response)
        child.poll.return_value = 1
        self.assertEqual(guard.status["state"], "unavailable")
        self.assertIsNone(guard.active_session)
        self.assertTrue(child.stdout.closed)

    def test_parent_exit_releases_both_handles_without_live_bus_calls(self):
        backend = FakeBackend()
        with (
            patch.object(session_awake, "GioBackend", return_value=backend),
            patch.object(session_awake.signal, "signal"),
            patch.object(session_awake.os, "getppid", return_value=99999),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            self.assertEqual(session_awake._hold(10000), 0)
        self.assertEqual(json.loads(out.getvalue())["state"], "active")
        self.assertEqual(
            [e[0] for e in backend.events], ["acquire", "acquire", "release", "release"]
        )


class FakeTake:
    def __init__(self, sid, worker, request_id):
        self.sid = sid
        self.request_id = request_id
        self.key = "fictional-session-key"
        self.updated = time.monotonic()
        self.child = FakeChild()
        self.close_count = 0

    def close(self):
        self.close_count += 1
        time.sleep(0.01)
        return 0

    def events(self, cursor):
        return {"cursor": cursor, "events": []}

    def audio(self, number, data, headers):
        del number, data, headers


class FakeChild:
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


class FakeLease:
    def __init__(self):
        self.starts = []
        self.stops = []
        self.lock = threading.Lock()

    def start(self, sid):
        with self.lock:
            self.starts.append(sid)
        return True

    def stop(self, sid):
        with self.lock:
            self.stops.append(sid)
        return True


class ControllerAwakeTest(unittest.TestCase):
    def setUp(self):
        self.awake = FakeLease()
        self.controller = service.Controller(worker=lambda _sid: None, awake=self.awake)
        self.take_patch = patch.object(service, "Take", FakeTake)
        self.take_patch.start()
        self.addCleanup(self.take_patch.stop)
        self.desk_patch = patch.object(service.desk, "session", return_value="")
        self.desk_patch.start()
        self.addCleanup(self.desk_patch.stop)

    @staticmethod
    def start(controller, sid="session-a", nonce="a" * 32):
        body = json.dumps({"session": sid, "request_id": nonce}).encode()
        return controller.dispatch("/v1/sessions", {}, body)

    def test_invalid_busy_and_reentry_do_not_duplicate_or_leak_leases(self):
        with self.assertRaises(service.Error):
            self.start(self.controller, sid="bad session")
        self.assertEqual(self.awake.starts, [])

        first = self.start(self.controller)
        repeated = self.start(self.controller)
        self.assertEqual(first, repeated)
        self.assertEqual(self.awake.starts, ["session-a"])

        with self.assertRaises(service.Error):
            self.start(self.controller, sid="session-b", nonce="b" * 32)
        with self.assertRaises(service.Error):
            self.start(self.controller, sid="session-a", nonce="c" * 32)
        self.assertEqual(self.awake.starts, ["session-a"])

        headers = {"Authorization": "Bearer " + first["key"], "X-Cursor": "0"}
        self.controller.dispatch("/v1/stop", headers, b"")
        self.assertEqual(self.awake.stops, ["session-a"])

    def test_expiry_and_worker_crash_each_release_once(self):
        for sid in ("idle-session", "crashed-session"):
            self.controller.idle = 30
            self.start(self.controller, sid=sid, nonce=(sid[0] * 32))
            take = self.controller.current
            if sid == "idle-session":
                self.controller.idle = 0
            else:
                take.child.returncode = 1
            self.controller.expire()
            self.assertIsNone(self.controller.current)
            self.assertEqual(take.close_count, 1)
            self.assertEqual(self.awake.stops.count(sid), 1)

    def test_awake_failure_does_not_block_a_valid_session(self):
        class UnavailableLease:
            def start(self, _sid):
                raise OSError("fictional D-Bus unavailable")

            def stop(self, _sid):
                raise OSError("fictional D-Bus unavailable")

        self.controller.awake = UnavailableLease()
        result = self.start(self.controller)
        self.assertEqual(result["session"], "session-a")
        self.assertEqual(self.controller.dispatch("/v1/health", {}, b"")["busy"], True)
        headers = {"Authorization": "Bearer " + result["key"], "X-Cursor": "0"}
        self.controller.dispatch("/v1/stop", headers, b"")
        self.assertIsNone(self.controller.current)

    def test_opt_in_health_exposes_only_nonsecret_inhibitor_state(self):
        backend = FakeBackend(display_error=OSError("fictional unavailable"))
        self.controller.awake = session_awake.SessionAwake(
            enabled=True, platform="linux", desktop="XFCE", backend=backend
        )
        result = self.start(self.controller)
        health = self.controller.dispatch("/v1/health", {}, b"")
        self.assertEqual(
            health["session_awake"],
            {
                "state": "partial",
                "system": True,
                "display": False,
                "reason": "partial-inhibitor-availability",
            },
        )
        self.assertNotIn("key", health["session_awake"])
        headers = {"Authorization": "Bearer " + result["key"], "X-Cursor": "0"}
        self.controller.dispatch("/v1/stop", headers, b"")

    def test_stop_close_error_still_releases_lease(self):
        result = self.start(self.controller)
        take = self.controller.current
        take.close = lambda: (_ for _ in ()).throw(OSError("fictional close error"))
        headers = {"Authorization": "Bearer " + result["key"], "X-Cursor": "0"}
        with self.assertRaises(OSError):
            self.controller.dispatch("/v1/stop", headers, b"")
        self.assertIsNone(self.controller.current)
        self.assertEqual(self.awake.stops, ["session-a"])

    def test_stop_racing_expiry_closes_and_releases_once(self):
        result = self.start(self.controller)
        headers = {"Authorization": "Bearer " + result["key"], "X-Cursor": "0"}
        gate = threading.Barrier(2)
        outcomes = []

        def stop():
            gate.wait()
            try:
                outcomes.append(self.controller.dispatch("/v1/stop", headers, b""))
            except service.Error:
                outcomes.append("expired")

        def expire():
            gate.wait()
            self.controller.expire(force=True)

        threads = [threading.Thread(target=stop), threading.Thread(target=expire)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(self.awake.stops, ["session-a"])
        self.assertEqual(self.controller.current, None)

    def test_activity_extends_awake_lease_manual_lock_and_idle_resume(self):
        class SimulatedDesktop(FakeBackend):
            def __init__(self):
                super().__init__()
                self.held = False
                self.manual_locked = False
                self.last_activity = 0

            def acquire_system(self):
                self.held = True
                return super().acquire_system()

            def release(self):
                super().release()
                self.held = False

            def lock_manually(self):
                self.manual_locked = True

            def idle(self, now, threshold):
                return not self.held and now - self.last_activity >= threshold

        desktop = SimulatedDesktop()
        guard = session_awake.SessionAwake(
            enabled=True, platform="linux", desktop="XFCE", backend=desktop
        )
        controller = service.Controller(worker=lambda _sid: None, awake=guard)
        controller.idle = 5
        clock = [0.0]
        take_patch = patch.object(service, "Take", FakeTake)
        desk_patch = patch.object(service.desk, "session", return_value="")
        time_patch = patch.object(
            service.time, "monotonic", side_effect=lambda: clock[0]
        )
        take_patch.start()
        desk_patch.start()
        time_patch.start()
        self.addCleanup(take_patch.stop)
        self.addCleanup(desk_patch.stop)
        self.addCleanup(time_patch.stop)

        result = self.start(controller)
        self.assertTrue(desktop.held)
        clock[0] = 4
        headers = {
            "Authorization": "Bearer " + result["key"],
            "X-Cursor": "0",
            "X-Sequence": "0",
        }
        controller.dispatch("/v1/audio", headers, b"")
        # Mac input extends the take, without a local XFCE keyboard event.
        self.assertEqual(controller.current.updated, clock[0])
        clock[0] = 8
        controller.expire()
        self.assertIsNotNone(controller.current)
        self.assertTrue(desktop.held)
        self.assertFalse(desktop.idle(clock[0], 5))

        desktop.lock_manually()
        self.assertTrue(desktop.manual_locked)
        clock[0] = 10
        controller.expire()
        self.assertIsNone(controller.current)
        self.assertFalse(desktop.held)
        self.assertTrue(desktop.idle(clock[0], 5))
        self.assertTrue(desktop.manual_locked)


if __name__ == "__main__":
    unittest.main()
