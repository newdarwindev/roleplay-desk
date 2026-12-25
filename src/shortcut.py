"""Global XFCE shortcuts registered only for the lifetime of the display."""

import json
import os
import select
import socket
import sys
import time
from pathlib import Path

from Xlib import XK, X, display
from Xlib.error import XError

if __package__:
    from . import desk, workspace
    from .linux_field import Writer, active, clipboard_owner
else:
    import desk
    import workspace
    from linux_field import Writer, active, clipboard_owner

ACTIONS = {"p": "reset", "c": "copy", "e": "run", "n": "next", "m": "edit"}


def register(server):
    root = server.screen().root
    modifiers = X.ControlMask | X.Mod1Mask
    keys = {}
    for letter, action in ACTIONS.items():
        errors = []

        def failure(error, _, errors=errors):
            errors.append(error)
            return True

        code = server.keysym_to_keycode(XK.string_to_keysym(letter))
        for locks in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
            root.grab_key(
                code,
                modifiers | locks,
                False,
                X.GrabModeAsync,
                X.GrabModeAsync,
                onerror=failure,
            )
        server.sync()
        if errors:
            root.ungrab_key(code, X.AnyModifier)
            print(f"Ctrl + Alt + {letter.upper()} already assigned", file=sys.stderr)
        else:
            keys[code] = action
    server.sync()
    return keys


def listen(channel):
    server = display.Display()
    parent = os.getppid()
    keys = register(server)
    writer = Writer()
    desktop_atom = server.intern_atom("_NET_WM_DESKTOP")
    watched = None
    target_desktop = None
    held = set()
    pending = {}
    released = {}
    resume = {}
    reset_at = 0.0

    def notify(**data):
        channel.send(json.dumps(data).encode())

    notify(keys=list(keys.values()))
    Path("shortcut.pid").write_text(str(os.getpid()))
    try:
        while os.getppid() == parent:
            # Coalesce synthetic release/press pairs from key repeat.
            for code in list(pending):
                if (
                    code in held
                    or server.pending_events()
                    or time.monotonic() < resume.get(code, 0)
                ):
                    continue
                if server.query_keymap()[code // 8] & (1 << (code % 8)):
                    continue
                action, target = pending.pop(code)
                try:
                    if not target or active(server) != target:
                        raise ValueError("Window changed · copy again")
                    notify(note=writer.apply(server, action))
                except ValueError as error:
                    if writer.field is not None:
                        writer.stage("", False)
                    notify(note=str(error))
                except Exception:  # noqa: BLE001 - editor may vanish between AT-SPI calls
                    # Editors can disappear between any two accessibility calls.
                    writer.stage("", False)
                    notify(note="Field unavailable · copy again")
            ready, _, _ = select.select(
                [channel, server],
                [],
                [],
                0 if server.pending_events() else 0.03 if pending else 1,
            )
            if channel in ready:
                message = channel.recv(120000)
                if not message:
                    return
                item = json.loads(message)
                if "watch" in item:
                    # Use the existing X connection instead of polling every desktop.
                    watched = server.create_resource_object(
                        "window", int(item["watch"], 16)
                    )
                    target_desktop = int(item["desktop"])
                    watched.change_attributes(event_mask=X.PropertyChangeMask)
                    workspace.keep_on_desktop(server, watched, target_desktop)
                    continue
                pending.clear()
                writer.stage(
                    item["code"],
                    item["slips"],
                    clipboard_owner(server) if item["code"] else None,
                )
            if not server.pending_events():
                continue
            event = server.next_event()
            if (
                event.type == X.PropertyNotify
                and event.window == watched
                and event.atom == desktop_atom
            ):
                workspace.keep_on_desktop(server, watched, target_desktop)
                continue
            if event.type not in (X.KeyPress, X.KeyRelease) or event.detail not in keys:
                continue
            code = event.detail
            if event.type == X.KeyRelease:
                held.discard(code)
                released[code] = event.time
                resume[code] = time.monotonic() + 0.025
                continue
            # X11 key repeat can be either another press or a synthetic
            # release/press pair with the same server timestamp.
            if code in held or released.get(code) == event.time:
                continue
            held.add(code)
            action = keys[code]
            if action in ("next", "edit"):
                # A passive X11 grab briefly takes GTK focus from the control.
                # Dispatch only once, after the real key release.
                try:
                    pending[code] = (action, active(server))
                except XError:
                    notify(note="Field unavailable · copy again")
                continue
            if action == "reset":
                if time.monotonic() - reset_at < 0.7:
                    continue
                reset_at = time.monotonic()
                state = desk.context()
                if state["problem"]["can_reset"]:
                    try:
                        desk.reset_problem(state["session"], state["problem"]["number"])
                        writer.stage("", False)
                    except ValueError:
                        pass
            elif action in ("copy", "run"):
                notify(action=action)
    finally:
        server.close()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as channel:
        listen(channel)
