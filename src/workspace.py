"""Reserve one named XFCE desktop without moving or renaming other workspaces."""

import re
import subprocess
import sys
import time

NAME = "🎙 Roleplay Desk"


def read(*args):
    return subprocess.check_output(args, text=True, timeout=3)


def run(*args):
    subprocess.run(args, check=True, timeout=3)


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
            for line in read("wmctrl", "-d").splitlines()
        ):
            return str(index)
        time.sleep(0.1)
    raise RuntimeError("XFCE workspace not available")


def area(desktop):
    line = next(
        row for row in read("wmctrl", "-d").splitlines() if row.split()[0] == desktop
    )
    match = re.search(r"WA:\s*(-?\d+),(-?\d+)\s+(\d+)x(\d+)", line)
    if match:
        return tuple(map(int, match.groups()))
    size = re.search(r"DG:\s*(\d+)x(\d+)", line)
    return (0, 0, int(size[1]), int(size[2]))


def tile(window, desktop, *, terminal=False):
    x, y, width, height = area(desktop)
    split = round(width * 0.68)
    left, w = (x + split + 3, width - split - 3) if terminal else (x, split - 3)
    run("wmctrl", "-ir", window, "-b", "remove,fullscreen")
    run("wmctrl", "-ir", window, "-b", "remove,maximized_vert,maximized_horz")
    # xfwm ignores CARDINAL hints. Send the real Motif property type using
    # distribution Python, which also supplies python3-xlib for the shortcut.
    run("/usr/bin/python3", "-B", __file__, "--borderless", window)
    time.sleep(0.07)
    run("wmctrl", "-ir", window, "-e", f"0,{left},{y},{w},{height}")
    time.sleep(0.06)
    run("wmctrl", "-ir", window, "-b", "add,maximized_vert")


def move(window, desktop, *, focus=False, terminal=False):
    run("wmctrl", "-ir", window, "-t", desktop)
    if focus:
        run("wmctrl", "-s", desktop)
        run("wmctrl", "-ia", window)
    tile(window, desktop, terminal=terminal)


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


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--borderless":
        borderless(sys.argv[2])
    elif len(sys.argv) == 3:
        move(sys.argv[1], sys.argv[2], focus=True)
    else:
        print(ensure())
