"""Reserve one named XFCE desktop without moving or renaming other workspaces."""

import subprocess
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


def move(window, desktop, *, focus=False, fullscreen=False):
    run("wmctrl", "-ir", window, "-t", desktop)
    if focus:
        run("wmctrl", "-s", desktop)
        run("wmctrl", "-ia", window)
    if fullscreen:
        run("wmctrl", "-ir", window, "-b", "add,fullscreen")


if __name__ == "__main__":
    print(ensure())
