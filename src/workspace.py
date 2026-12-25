"""Reserve one named XFCE desktop without moving or renaming other workspaces."""

import json
import os
import re
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

NAME = "🎙 Roleplay Desk"


def read(*args, timeout=3):
    return subprocess.check_output(args, text=True, timeout=timeout)


def run(*args):
    subprocess.run(args, check=True, timeout=8)


def ensure():
    prop = ("xfconf-query", "-c", "xfwm4", "-p")
    names = read(*prop, "/general/workspace_names").splitlines()[2:]
    count = int(read(*prop, "/general/workspace_count"))
    if NAME not in names[:count]:
        if len(names) < count:
            names.extend(f"Workspace {i + 1}" for i in range(len(names), count))
        names = names[:count] + [NAME] + names[count:]
        run(*prop, "/general/workspace_count", "-s", str(count + 1))
        run(
            *prop,
            "/general/workspace_names",
            "-a",
            *(arg for title in names for arg in ("-t", "string", "-s", title)),
        )
    index = names.index(NAME)
    for _ in range(20):
        if any(
            line.split()[0] == str(index)
            and (
                line.endswith(NAME)
                or (
                    line.endswith("N/A")
                    and NAME in read(*prop, "/general/workspace_names").splitlines()[2:]
                )
            )
            for line in read("wmctrl", "-d", timeout=8).splitlines()
        ):
            return str(index)
        time.sleep(0.1)
    raise RuntimeError("XFCE workspace not available")


def area(desktop):
    line = next(
        row
        for row in read("wmctrl", "-d", timeout=8).splitlines()
        if row.split()[0] == desktop
    )
    match = re.search(r"WA:\s*(-?\d+),(-?\d+)\s+(\d+)x(\d+)", line)
    if match:
        return tuple(map(int, match.groups()))
    size = re.search(r"DG:\s*(\d+)x(\d+)", line)
    return (0, 0, int(size[1]), int(size[2]))


def maximize(window, desktop):
    x, y, width, height = area(desktop)
    run("wmctrl", "-ir", window, "-b", "remove,fullscreen")
    run("wmctrl", "-ir", window, "-b", "remove,maximized_vert,maximized_horz")
    # xfwm ignores CARDINAL hints. Send the real Motif property type using
    # distribution Python, which also supplies python3-xlib for the shortcut.
    run("/usr/bin/python3", "-B", __file__, "--borderless", window)
    time.sleep(0.07)
    run("wmctrl", "-ir", window, "-e", f"0,{x},{y},{width},{height}")
    time.sleep(0.06)
    run("wmctrl", "-ir", window, "-b", "add,maximized_vert,maximized_horz")


def move(window, desktop, *, focus=False):
    run("wmctrl", "-ir", window, "-t", desktop)
    if focus:
        run("wmctrl", "-s", desktop)
        run("wmctrl", "-ia", window)
    maximize(window, desktop)


def borderless(window):
    from Xlib import display

    server = display.Display()
    try:
        resource = server.create_resource_object("window", int(window, 16))
        atom = server.intern_atom("_MOTIF_WM_HINTS")
        resource.change_property(atom, atom, 32, [2, 0, 0, 0, 0])
        server.sync()
    finally:
        server.close()


def panel_desktop(server, window):
    """Only accept our Chromium app, never a tab with a similar title."""
    from Xlib import X, Xatom
    from Xlib.error import BadWindow

    try:
        identity = window.get_wm_class()
        if not identity or identity[-1] != "RoleplayDeskDisplay":
            return None
        name = window.get_full_property(
            server.intern_atom("_NET_WM_NAME"), X.AnyPropertyType
        )
        if not name or name.value != "Roleplay Desk · Workspace".encode():
            return None
        prop = window.get_full_property(
            server.intern_atom("_NET_WM_DESKTOP"), Xatom.CARDINAL
        )
        if prop and len(prop.value) == 1:
            return prop.value[0]
    except BadWindow:
        # A client can disappear after XFCE publishes its window list.
        pass
    return None


def find_panel(server):
    """XFCE lists clients in creation order. Check the new app first."""
    from Xlib import Xatom

    clients = server.screen().root.get_full_property(
        server.intern_atom("_NET_CLIENT_LIST"), Xatom.WINDOW
    )
    if clients:
        for xid in reversed(clients.value):
            window = server.create_resource_object("window", xid)
            desktop = panel_desktop(server, window)
            if desktop is not None:
                return f"0x{xid:08x}", str(desktop)
    return None


def request(server, window, name, *data):
    from Xlib import X
    from Xlib.protocol.event import ClientMessage

    server.screen().root.send_event(
        ClientMessage(
            window=window,
            client_type=server.intern_atom(name),
            data=(32, [*data, *([0] * (5 - len(data)))]),
        ),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
    )


def keep_on_desktop(server, window, target):
    desktop = panel_desktop(server, window)
    if desktop is None:
        return False
    if desktop != target:
        request(server, window, "_NET_WM_DESKTOP", target, 2)
        server.flush()
    return True


def activate_panel(server, xid, target):
    """Reuse the registered window without unmaximizing it during a take."""
    window = server.create_resource_object("window", xid)
    if not keep_on_desktop(server, window, target):
        return False
    request(server, server.screen().root, "_NET_CURRENT_DESKTOP", target, 0)
    request(server, window, "_NET_ACTIVE_WINDOW", 2, 0)
    server.sync()
    return True


def activate_registered(server, marker=Path("panel-window.json"), timeout=5.4):
    """Wait for the running panel to replace any stale startup marker."""
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            item = json.loads(marker.read_text())
            pid, xid, desktop = item["pid"], item["window"], item["desktop"]
            if (
                type(pid) is int
                and pid > 0
                and re.fullmatch(r"0x[0-9a-fA-F]{1,8}", xid)
                and re.fullmatch(r"[0-9]{1,5}", desktop)
            ):
                os.kill(pid, 0)
                if activate_panel(server, int(xid, 16), int(desktop)):
                    return True
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
        time.sleep(0.1)
    return False


if __name__ == "__main__":
    if sys.argv[1:] == ["--activate-panel"]:
        from Xlib import display

        with closing(display.Display()) as server:
            if not activate_registered(server):
                raise SystemExit("The local Roleplay Desk display is unavailable")
    elif sys.argv[1:] == ["--find-panel"]:
        from Xlib import display

        with closing(display.Display()) as server:
            if found := find_panel(server):
                print(*found)
    elif len(sys.argv) == 3 and sys.argv[1] == "--borderless":
        borderless(sys.argv[2])
    elif len(sys.argv) == 3:
        from Xlib import display

        with closing(display.Display()) as server:
            if not activate_panel(server, int(sys.argv[1], 16), int(sys.argv[2])):
                raise SystemExit("The registered Roleplay Desk window is unavailable")
    else:
        print(ensure())
