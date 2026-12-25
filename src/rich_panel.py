"""Private XFCE display. No HTTP server, remote debug port or general shell binding."""

import base64
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

if __package__:
    from . import controls, desk, examples, logbook, telemetry, workspace
else:
    import controls
    import desk
    import examples
    import logbook
    import telemetry
    import workspace

URL = (Path(__file__).resolve().parents[1] / "panel/index.html").as_uri()


class Display:
    def __init__(self, page, desktop, keys=None):
        self.page = page
        self.keys = keys
        self.enabled = False
        self.receipt = {}
        self.sent = 0
        self.scope = None
        self.version = ""
        self.desktop = desktop
        self.sampler = telemetry.Processes()
        self.current = ""
        self.profile = None
        self.last = ""
        self.last_preview = 0
        self.reply = {}
        self.samples = []
        self.rendered = None
        self.consoles = {}
        self.problem = None
        page.expose_binding("terminalControl", self.terminal)
        page.expose_binding("exampleAction", self.button)
        page.expose_binding("readArchive", self.archive)
        page.expose_binding("resetProblem", self.reset)
        page.expose_binding("authorizeMac", self.allow)

    def allow(self, source, sid, enabled):
        state = desk.context()
        if (
            not self.local(source)
            or not sid
            or sid != self.current
            or sid != state["session"]
            or state["status"] == "Session ended"
            or type(enabled) is not bool
        ):
            return False
        self.enabled = enabled
        self.sent = 0
        return True

    def stage(self, code):
        if self.keys:
            mode = (self.profile or {}).get("mode")
            self.keys.channel.send(
                json.dumps({"code": code, "slips": mode != "real"}).encode()
            )

    def notify(self, message):
        self.page.evaluate("s=>window.shortcutNote(s)", message)

    def keys_pending(self):
        if self.keys:
            while True:
                try:
                    raw = self.keys.channel.recv(4096)
                except BlockingIOError:
                    return
                if not raw:
                    raise RuntimeError("Keyboard listener disconnected")
                item = json.loads(raw)
                if "keys" in item:
                    self.page.evaluate("k=>window.showKeys(k)", item["keys"])
                elif "note" in item:
                    self.notify(item["note"])
                elif item.get("action") in ("copy", "run"):
                    action = item["action"]
                    index = self.page.evaluate(
                        "action=>window.selectedExample(action)", action
                    )
                    if index is None:
                        self.notify("No complete example")
                        continue
                    self.invoke(action, index)

    def invoke(self, action, index):
        try:
            result = self.perform(action, index, self.version)
            if isinstance(result, dict):
                self.page.evaluate("r=>window.exampleTerminal.open(r)", result)
                return "Opened on Strix"
        except (OSError, ValueError, subprocess.SubprocessError):
            result = "Unavailable"
        self.notify(result)
        return result

    def companion(self, state):
        request = controls.receive(state)
        if request:
            index = request["index"]
            result = "Example changed"
            if 0 <= index < len(self.samples) and controls.permitted(
                self.samples[index], self.enabled
            ):
                result = self.invoke("run", index)
            self.receipt = {"id": request["id"], "result": result}
            self.sent = 0
        if time.monotonic() - self.sent >= 1:
            controls.publish(state, self.samples, self.enabled, self.receipt)
            self.sent = time.monotonic()

    def close_consoles(self):
        while self.consoles:
            _, console = self.consoles.popitem()
            console.close()

    def terminal(self, source, action, key):
        if (
            not self.local(source)
            or not isinstance(key, str)
            or key not in self.consoles
        ):
            return None
        if action not in ("read", "close"):
            return None
        result = self.consoles[key].poll() if action == "read" else None
        if not result or result["status"] is not None:
            self.consoles.pop(key).close()
        return result

    def reset(self, source, sid, number):
        if not self.local(source):
            return False
        try:
            return desk.reset_problem(sid, number)
        except ValueError:
            return False

    def local(self, source):
        return (
            source["page"] == self.page
            and source["frame"] == self.page.main_frame
            and self.page.url == URL
        )

    def button(self, source, action, index, version):
        if not self.local(source):
            return "Unavailable"
        return self.perform(action, index, version)

    def perform(self, action, index, version):
        if type(index) is not int or not 0 <= index < len(self.samples):
            return "Unavailable"
        state = desk.context(local=True)
        if (
            version != state["session"] + "@" + state["question_at"]
            or self.reply != state["response"]
            or self.reply.get("phase") not in ("ready", "retained")
        ):
            return "Answer changed"
        item = self.samples[index]
        if action == "copy":
            result = examples.clipboard(item["code"])
            self.stage(item["code"])
            return result
        if action == "run":
            language = item["language"]
            if examples.ALIASES.get(language, language) not in examples.RUNNERS:
                return "Unsupported language"
            if len(self.consoles) >= 4:
                return "Four running"
            console = examples.Console(item["language"], item["code"])
            self.consoles[console.key] = console
            return {"key": console.key, "language": console.language}
        return "Unavailable"

    def archive(self, source, action, value):
        if not self.local(source):
            return None
        current = desk.context()
        if current["session"] and current["status"] != "Session ended":
            return None
        if action == "list":
            return logbook.page(value)
        if action == "open" and isinstance(value, str) and 0 < len(value) <= 64:
            return logbook.get(value)
        return None

    def thumbnails(self, state):
        if not self.current or state["status"] == "Session ended":
            return
        directory = telemetry.preview_path(self.current)
        if not directory.is_dir():
            return
        for path in sorted(directory.glob("*.jpg")):
            if not path.stem.isdigit() or int(path.stem) <= self.last_preview:
                continue
            try:
                instant = path.stat().st_mtime
                data = base64.b64encode(path.read_bytes()).decode()
            except FileNotFoundError:
                continue
            self.last_preview = int(path.stem)
            self.page.evaluate(
                "s=>window.addPreview(s)",
                {
                    "session": self.current,
                    "number": self.last_preview,
                    "at": instant,
                    "src": "data:image/jpeg;base64," + data,
                },
            )

    def update(self):
        state = desk.context(local=True)
        state.pop("display", None)
        sid = state["session"]
        root = Path("sessions") / sid
        scope = (sid, state["problem"]["number"], state["status"] == "Session ended")
        if self.scope != scope:
            self.stage("")
            self.enabled = False
            self.receipt = {}
            self.scope = scope
            self.sent = 0
        if sid != self.current or self.problem != state["problem"]["number"]:
            self.close_consoles()
            self.problem = state["problem"]["number"]
        if sid != self.current:
            self.current = sid
            self.profile = None
            self.last_preview = 0
            self.rendered = None
        if sid and not self.profile and "resume" in state["activity"]:
            record = logbook.get(sid, summary=True)
            if record:
                self.profile = record["profile"]
        state["profile"] = self.profile
        state["macEnabled"] = self.enabled
        state["processes"] = self.sampler.sample(root)
        signature = json.dumps(state)
        if self.last != signature:
            data = self.page.evaluate("s=>window.renderDesk(s)", state)
            self.last = signature
            samples = data.pop("samples")
            version = sid + "@" + state["question_at"]
            if (
                self.samples != samples
                or self.version != version
                or self.reply != state["response"]
            ):
                self.sent = 0
            self.version = version
            self.samples = samples
            self.reply = state["response"]
            if sid and data != self.rendered:
                self.rendered = data
                telemetry.write(
                    root / "display.json",
                    {**data, "question": state["question_at"], "at": time.time()},
                )
        self.keys_pending()
        self.companion(state)
        self.thumbnails(state)


def find_window():
    # The distribution interpreter provides python3-xlib.
    found = workspace.read(
        "/usr/bin/python3", "-B", workspace.__file__, "--find-panel", timeout=10
    ).split()
    return found or None


def place_panel(page, desktop):
    # Keep the same browser alive while a busy X server catches up.
    while not page.is_closed():
        try:
            window = find_window()
            if window:
                workspace.move(window[0], desktop)
                return window[0]
        except (OSError, subprocess.SubprocessError) as error:
            print(f"Retrying panel placement: {error}", flush=True)
        page.wait_for_timeout(1000)
    return None


def configure_profile(profile):
    preferences = Path(profile) / "Default/Preferences"
    preferences.parent.mkdir(exist_ok=True, parents=True)
    preferences.write_text(json.dumps({"browser": {"custom_chrome_frame": False}}))


def main(keys):
    os.umask(0o077)
    desktop = workspace.ensure()
    marker = Path("panel-window.json")
    marker.unlink(missing_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="roleplay-ui-") as profile,
        sync_playwright() as pw,
    ):
        # The isolated app window asks XFCE for system borders, then workspace.maximize
        # removes those borders without removing the user's toolbar.
        configure_profile(profile)
        ctx = pw.chromium.launch_persistent_context(
            profile,
            executable_path="/usr/bin/chromium",
            headless=False,
            chromium_sandbox=True,
            no_viewport=True,
            ignore_default_args=["--enable-automation"],
            args=[
                "--app=" + URL,
                "--class=RoleplayDeskDisplay",
                "--window-size=1024,780",
                "--disable-session-crashed-bubble",
                "--disable-background-networking",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows",
                "--no-first-run",
            ],
        )
        display = None
        try:
            for _ in range(45):
                page = next((p for p in ctx.pages if p.url == URL), None)
                if page:
                    break
                if ctx.pages:
                    ctx.pages[0].wait_for_timeout(80)
                else:
                    ctx.wait_for_event("page", timeout=4000)
            if not page:
                raise RuntimeError("Application window missing")
            page.wait_for_function(
                "typeof window.renderDesk === 'function'", timeout=5000
            )
            display = Display(page, desktop, keys)
            display.update()
            window = place_panel(page, desktop)
            if not window:
                return
            keys.channel.send(
                json.dumps({"watch": window, "desktop": desktop}).encode()
            )
            telemetry.write(
                marker, {"window": window, "desktop": desktop, "pid": os.getpid()}
            )
            while not page.is_closed():
                display.update()
                page.wait_for_timeout(160 if desk.session() else 350)
        finally:
            if display:
                display.close_consoles()
            marker.unlink(missing_ok=True)
            ctx.close()


def shortcut():
    marker = Path("shortcut.pid")
    marker.unlink(missing_ok=True)
    channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with child:
        proc = subprocess.Popen(
            [
                "/usr/bin/python3",
                "-B",
                str(Path(__file__).with_name("shortcut.py")),
                str(child.fileno()),
            ],
            pass_fds=(child.fileno(),),
        )
    channel.setblocking(False)
    proc.channel = channel
    for _ in range(300):
        if proc.poll() is not None:
            raise RuntimeError("Cannot register reset shortcut")
        if marker.exists() and marker.read_text() == str(proc.pid):
            return proc
        time.sleep(0.05)
    proc.terminate()
    proc.wait(timeout=4)
    raise RuntimeError("Reset shortcut did not start")


if __name__ == "__main__":
    keys = shortcut()
    try:
        main(keys)
    finally:
        keys.channel.close()
        keys.terminate()
        keys.wait(timeout=4)
        Path("shortcut.pid").unlink(missing_ok=True)
