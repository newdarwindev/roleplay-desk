"""Opt-in, active-session Linux/XFCE idle and display inhibition.

Set ROLEPLAY_DESK_KEEP_AWAKE=1 and, for a systemd --user service without
XDG_CURRENT_DESKTOP, ROLEPLAY_DESK_AWAKE_DESKTOP=XFCE. Inhibitors are owned by
a short-lived system-Python helper and disappear with its D-Bus connections.
"""

import json
import os
import select
import signal
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

SYSTEM_BUS = "unix:path=/run/dbus/system_bus_socket"


def _desktop_hint(env):
    value = env.get("ROLEPLAY_DESK_AWAKE_DESKTOP") or env.get("XDG_CURRENT_DESKTOP", "")
    return {part.strip().casefold() for part in value.split(":") if part.strip()}


def _bus_environment(env):
    result = env.copy()
    runtime = result.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    result.setdefault("XDG_RUNTIME_DIR", runtime)
    result.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    result.setdefault("DISPLAY", ":0")
    return result


def _state(system, display, reason=None):
    if system and display:
        state = "active"
    elif system or display:
        state = "partial"
    else:
        state = "unavailable"
    return {
        "state": state,
        "system": bool(system),
        "display": bool(display),
        "reason": reason,
    }


class GioBackend:
    """Scoped D-Bus connections for login1 and the desktop screensaver."""

    def __init__(
        self, gio=None, glib=None, *, system_address=SYSTEM_BUS, session_address=None
    ):
        if gio is None or glib is None:
            from gi.repository import Gio, GLib

            gio, glib = Gio, GLib
        self.Gio = gio
        self.GLib = glib
        self.errors = (
            getattr(glib, "Error", OSError),
            OSError,
            TypeError,
            ValueError,
            RuntimeError,
        )
        self.system_address = system_address
        env = _bus_environment(os.environ)
        self.session_address = session_address or env["DBUS_SESSION_BUS_ADDRESS"]
        self.system_bus = None
        self.session_bus = None
        self.system_fd = None
        self.display_cookie = None
        self.display_target = None

    def _connect(self, address):
        flags = (
            self.Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | self.Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        )
        return self.Gio.DBusConnection.new_for_address_sync(address, flags, None, None)

    def acquire_system(self):
        try:
            self.system_bus = self._connect(self.system_address)
            reply, descriptors = self.system_bus.call_with_unix_fd_list_sync(
                "org.freedesktop.login1",
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                "Inhibit",
                self.GLib.Variant(
                    "(ssss)",
                    (
                        "idle:sleep",
                        "Roleplay Desk",
                        "Active interview session",
                        "block",
                    ),
                ),
                self.GLib.VariantType.new("(h)"),
                self.Gio.DBusCallFlags.NONE,
                1500,
                None,
                None,
            )
            self.system_fd = descriptors.get(reply.unpack()[0])
            return self.system_fd
        except self.errors:
            self.close_system()
            return None

    def close_system(self):
        if self.system_fd is not None:
            with suppress(OSError):
                os.close(self.system_fd)
            self.system_fd = None
        self._close_bus("system_bus")

    def _display_target(self):
        # XFCE can expose only its native name. Use an existing owner so this
        # can never activate another saver or send its replacement an old cookie.
        for name in ("org.xfce.ScreenSaver", "org.freedesktop.ScreenSaver"):
            try:
                owner = self.session_bus.call_sync(
                    "org.freedesktop.DBus",
                    "/org/freedesktop/DBus",
                    "org.freedesktop.DBus",
                    "GetNameOwner",
                    self.GLib.Variant("(s)", (name,)),
                    self.GLib.VariantType.new("(s)"),
                    self.Gio.DBusCallFlags.NO_AUTO_START,
                    250,
                    None,
                ).unpack()[0]
            except self.errors:
                continue
            return owner, "/" + name.replace(".", "/"), name
        return None

    def acquire_display(self):
        try:
            self.session_bus = self._connect(self.session_address)
            self.display_target = self._display_target()
            if self.display_target is None:
                self.close_display()
                return None
            reply = self.session_bus.call_sync(
                *self.display_target,
                "Inhibit",
                self.GLib.Variant(
                    "(ss)", ("Roleplay Desk", "Active interview session")
                ),
                self.GLib.VariantType.new("(u)"),
                self.Gio.DBusCallFlags.NO_AUTO_START,
                1500,
                None,
            )
            self.display_cookie = reply.unpack()[0]
            return self.display_cookie
        except self.errors:
            # A timed-out Inhibit may have succeeded remotely. Closing this
            # private connection releases any cookie owned by its D-Bus name.
            self.close_display()
            return None

    def close_display(self):
        bus, cookie, target = self.session_bus, self.display_cookie, self.display_target
        self.session_bus = None
        self.display_cookie = None
        self.display_target = None
        if bus is None:
            return
        try:
            if cookie is not None and target is not None:
                with suppress(*self.errors):
                    bus.call_sync(
                        *target,
                        "UnInhibit",
                        self.GLib.Variant("(u)", (cookie,)),
                        self.GLib.VariantType.new("()"),
                        self.Gio.DBusCallFlags.NO_AUTO_START,
                        1000,
                        None,
                    )
        finally:
            # Private connection close is the fallback if UnInhibit fails or
            # times out; the screensaver service drops this caller's cookies.
            with suppress(*self.errors):
                bus.close_sync(None)

    def _close_bus(self, attribute):
        bus = getattr(self, attribute)
        setattr(self, attribute, None)
        if bus is not None:
            with suppress(*self.errors):
                bus.close_sync(None)

    def release(self):
        try:
            self.close_display()
        finally:
            self.close_system()


def _acquire(backend):
    system = display = False
    with suppress(OSError, RuntimeError):
        system = backend.acquire_system() is not None
    with suppress(OSError, RuntimeError):
        display = backend.acquire_display() is not None
    if not system and not display:
        return _state(False, False, "desktop-inhibitors-unavailable")
    return _state(
        system,
        display,
        None if system and display else "partial-inhibitor-availability",
    )


class SessionAwake:
    """One best-effort inhibitor lease, tied to one active service session."""

    def __init__(
        self, *, enabled=None, platform=None, desktop=None, backend=None, popen=None
    ):
        env = os.environ
        self.enabled = (
            env.get("ROLEPLAY_DESK_KEEP_AWAKE") == "1"
            if enabled is None
            else enabled is True
        )
        self.platform = sys.platform if platform is None else platform
        self.desktop = desktop if desktop is not None else ":".join(_desktop_hint(env))
        self.backend = backend
        self.popen = subprocess.Popen if popen is None else popen
        self._lock = threading.Lock()
        self._session = None
        self._process = None
        self._status = {
            "state": "off" if not self.enabled else "idle",
            "system": False,
            "display": False,
            "reason": None,
        }

    @property
    def status(self):
        with self._lock:
            process = self._process
            if (
                process is not None
                and process.poll() is not None
                and self._session is not None
            ):
                if process.stdout is not None:
                    process.stdout.close()
                self._session = None
                self._process = None
                self._status = _state(False, False, "inhibitor-helper-exited")
            return dict(self._status)

    @property
    def active_session(self):
        with self._lock:
            return self._session

    def _eligible(self, session):
        if not self.enabled:
            self._status = {
                "state": "off",
                "system": False,
                "display": False,
                "reason": None,
            }
            return False
        if self.platform != "linux" or "xfce" not in _desktop_hint(
            {"ROLEPLAY_DESK_AWAKE_DESKTOP": self.desktop}
        ):
            self._status = _state(False, False, "xfce-not-confirmed")
            return False
        return isinstance(session, str) and bool(session)

    def start(self, session):
        with self._lock:
            if not self._eligible(session):
                return False
            if self._session == session:
                return self._status["system"] or self._status["display"]
            if self._session is not None:
                return False
            if self.backend is not None:
                self._status = _acquire(self.backend)
                if self._status["state"] == "unavailable":
                    return False
                self._session = session
                return True
            return self._start_helper(session)

    def _start_helper(self, session):
        python = Path("/usr/bin/python3")
        if not python.is_file() or not os.access(python, os.X_OK):
            self._status = _state(False, False, "system-python-unavailable")
            return False
        env = _bus_environment(os.environ)
        try:
            child = self.popen(
                [
                    str(python),
                    "-IB",
                    str(Path(__file__).resolve()),
                    "--hold",
                    str(os.getpid()),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                env=env,
                start_new_session=True,
            )
        except (OSError, subprocess.SubprocessError):
            self._status = _state(False, False, "inhibitor-helper-unavailable")
            return False
        try:
            ready, _, _ = select.select([child.stdout], [], [], 4)
            state = json.loads(child.stdout.readline(512) if ready else "")
            if not isinstance(state, dict) or not all(
                type(state.get(k)) is bool for k in ("system", "display")
            ):
                raise ValueError("Invalid helper response")
            state = _state(state["system"], state["display"], state.get("reason"))
        except (OSError, ValueError):
            state = _state(False, False, "desktop-api-unavailable")
        if state["state"] == "unavailable":
            self._status = state
            self._stop_process(child)
            return False
        if child.poll() is not None:
            self._status = _state(False, False, "inhibitor-helper-exited")
            self._stop_process(child)
            return False
        self._session = session
        self._process = child
        self._status = state
        return True

    @staticmethod
    def _stop_process(child):
        if child.poll() is None:
            try:
                child.terminate()
            except OSError:
                pass
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if child.stdout is not None:
            child.stdout.close()

    def stop(self, session):
        with self._lock:
            if self._session != session:
                return False
            child, backend = self._process, self.backend
            self._session = self._process = None
            self._status = {
                "state": "idle" if self.enabled else "off",
                "system": False,
                "display": False,
                "reason": None,
            }
            if child is not None:
                self._stop_process(child)
            elif backend is not None:
                with suppress(OSError, RuntimeError):
                    backend.release()
        return True


def _hold(owner_pid):
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    backend = None
    try:
        try:
            backend = GioBackend()
        except (ImportError, OSError, ValueError, RuntimeError):
            print(json.dumps(_state(False, False, "gio-unavailable")), flush=True)
            return 1
        state = _acquire(backend)
        print(json.dumps(state), flush=True)
        if state["state"] == "unavailable":
            return 1
        while os.getppid() == owner_pid and not stop.wait(0.25):
            pass
        return 0
    finally:
        if backend is not None:
            backend.release()


def from_environment():
    return SessionAwake()


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--hold":
    try:
        raise SystemExit(_hold(int(sys.argv[2])))
    except (KeyboardInterrupt, ValueError):
        raise SystemExit(1) from None
