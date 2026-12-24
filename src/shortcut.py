"""One XFCE passive shortcut. The desktop releases it when the panel stops."""

import os
import select
import time
from pathlib import Path

from Xlib import XK, X, display

if __package__:
    from . import desk
else:
    import desk


def listen():
    server = display.Display()
    root = server.screen().root
    parent = os.getppid()
    code = server.keysym_to_keycode(XK.string_to_keysym("p"))
    modifiers = X.ControlMask | X.Mod1Mask
    errors = []

    def failure(error, _):
        errors.append(error)
        return True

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
        raise RuntimeError("Ctrl + Alt + P is already assigned")
    previous = 0.0
    Path("shortcut.pid").write_text(str(os.getpid()))
    try:
        while os.getppid() == parent:
            if (
                not server.pending_events()
                and not select.select([server], [], [], 1)[0]
            ):
                continue
            event = server.next_event()
            if (
                event.type != X.KeyPress
                or event.detail != code
                or time.monotonic() - previous < 0.7
            ):
                continue
            previous = time.monotonic()
            state = desk.context()
            if state["problem"]["can_reset"]:
                try:
                    desk.reset_problem(state["session"], state["problem"]["number"])
                except ValueError:
                    continue
    finally:
        server.close()


if __name__ == "__main__":
    listen()
