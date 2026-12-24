"""Change only the selected range of a focused, accessible X11 text control."""

import time
from collections import deque
from pathlib import Path

import gi
from Xlib import XK, X
from Xlib.protocol.event import KeyPress, KeyRelease

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi as A
from gi.repository import GLib

if __package__:
    from . import examples, steps
else:
    import examples
    import steps

S = A.StateType
ALLOWED = {A.Role.TEXT, A.Role.ENTRY, A.Role.PARAGRAPH, A.Role.EDITBAR}
A.set_timeout(150, 300)


def pump():
    """Process pending D-Bus/AT-SPI events during the shortcut's select loop."""
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


def active(server):
    root = server.screen().root
    prop = root.get_full_property(
        server.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType
    )
    if not prop or not prop.value[0]:
        return None
    window = server.create_resource_object("window", prop.value[0])
    pid = window.get_full_property(server.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
    if pid:
        return window.id, pid.value[0]


def same_process_family(first, second):
    """Chromium renderer accessibility apps are child processes of the X window owner."""
    if first == second:
        return True
    for origin, target in ((first, second), (second, first)):
        current = origin
        for _ in range(12):
            try:
                status = Path(f"/proc/{current}/status").read_text()
                parent = int(
                    next(
                        line.split()[1]
                        for line in status.splitlines()
                        if line.startswith("PPid:")
                    )
                )
            except (FileNotFoundError, StopIteration, ValueError, PermissionError):
                break
            if parent == target:
                return True
            if parent <= 1 or parent == current:
                break
            current = parent
    return False


def eligible(field):
    pump()
    field.clear_cache()
    state = field.get_state_set()
    if (
        field.get_role() not in ALLOWED
        or any(
            not state.contains(flag)
            for flag in (S.FOCUSED, S.EDITABLE, S.SENSITIVE, S.SHOWING)
        )
        or state.contains(S.READ_ONLY)
    ):
        return False
    attrs = field.get_attributes()
    return (
        attrs.get("text-input-type") != "password"
        and attrs.get("type") != "password"
        and field.is_text()
        and (field.is_editable_text() or attrs.get("tag") in {"textarea", "input"})
    )


def focused(pid):
    # Inspect roles and focus only on a deliberate keypress. Never read text
    # while searching. Only traverse the active application.
    pump()
    deadline = time.monotonic() + 1.6
    desktop = A.get_desktop(0)
    desktop.clear_cache()
    candidates = []
    apps = [desktop.get_child_at_index(i) for i in range(desktop.get_child_count())]
    apps = [app for app in apps if app is not None]
    for app in apps:
        if not same_process_family(app.get_process_id(), pid):
            continue
        app.clear_cache()
        pending = deque([app])
        while pending:
            if time.monotonic() >= deadline:
                raise ValueError("Editor busy · retry")
            field = pending.popleft()
            field.clear_cache()
            states = field.get_state_set()
            if states.contains(S.FOCUSED) and eligible(field):
                candidates.append(field)
            if field.get_role() in (A.Role.TERMINAL, A.Role.PASSWORD_TEXT):
                continue
            for j in range(min(500, field.get_child_count())):
                child = field.get_child_at_index(j)
                if child is not None:
                    pending.append(child)
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError("Focus an editable text field")


def selection(field):
    count = A.Text.get_n_selections(field)
    if count == 1:
        span = A.Text.get_selection(field, 0)
        return tuple(sorted((span.start_offset, span.end_offset)))
    if count:
        raise ValueError("Select one range")
    pos = field.get_caret_offset()
    return pos, pos


def clipboard_owner(server):
    return server.get_selection_owner(server.intern_atom("CLIPBOARD"))


def web_size(field, edge):
    # Chromium exposes one extra line break in the accessibility tree when
    # the last character in a textarea is a newline.
    size = field.get_character_count()
    if edge and size == edge + 1 and A.Text.get_text(field, edge - 1, size) == "\n\n":
        return edge
    return size


def settled(check):
    # Browser accessibility updates arrive asynchronously.
    until = time.monotonic() + 0.45
    while True:
        pump()
        if check():
            return True
        if time.monotonic() >= until:
            return False
        time.sleep(0.012)


class Writer:
    def __init__(self):
        self.code = self.previous = self.mode = ""
        self.field = None
        self.plan = deque()

    def stage(self, code, slips, clipboard=None):
        self.clipboard = clipboard
        self.previous = self.code if code and code != self.code else self.previous
        if not code:
            self.previous = ""
        self.code = code
        self.field = None
        self.slips = slips
        self.mode = ""
        self.plan.clear()

    def start(self, server, mode):
        window = active(server)
        if not window:
            raise ValueError("No active X11 window")
        field = focused(window[1])
        left, right = selection(field)
        if not 0 <= left <= right <= field.get_character_count() or right - left > 8000:
            raise ValueError("Select a shorter snippet")
        if mode == "next" and right != left:
            raise ValueError("Place the caret or use Edit")
        if mode == "edit" and right == left:
            if not self.previous or left < len(self.previous):
                raise ValueError("Select the previous snippet")
            left -= len(self.previous)
            if A.Text.get_text(field, left, right) != self.previous:
                raise ValueError("Select the previous snippet")
        source = A.Text.get_text(field, left, right) if left < right else ""
        if len(source) != right - left:
            raise ValueError("Editor does not support ranges")
        self.plan = deque(steps.changes(source, self.code, slips=self.slips))
        self.owner = window
        self.field = field
        self.anchor = left
        self.region = source
        self.selection = selection(field)
        self.mode = mode

    def web_change(self, server, start, count, text):
        """Chromium exposes Text selection but no EditableText interface.

        Address a single Paste or Delete directly to the checked X11 window.
        Never send Enter, use global key injection or read clipboard contents.
        """
        field = self.field
        window = server.get_input_focus().focus
        if getattr(window, "id", None) != self.owner[0]:
            raise ValueError("Browser focus changed")
        if not self.clipboard or clipboard_owner(server) != self.clipboard:
            raise ValueError("Clipboard changed · copy again")
        raw_size = field.get_character_count()
        before = web_size(field, start + count)
        if count:
            if A.Text.get_n_selections(field):
                ok = A.Text.set_selection(field, 0, start, start + count)
            else:
                ok = A.Text.add_selection(field, start, start + count)
        else:
            ok = field.set_caret_offset(start)
        requested = (start, start + count)
        if not ok or not settled(lambda: selection(field) == requested):
            raise ValueError("Browser rejected the selection")
        code = server.keysym_to_keycode(XK.string_to_keysym("v" if text else "Delete"))
        if not code or (not text and not count):
            raise ValueError("Keyboard unavailable")
        if text:
            if clipboard_owner(server) != self.clipboard:
                raise ValueError("Clipboard changed · copy again")
            examples.clipboard(text)
            self.clipboard = clipboard_owner(server)
        try:
            if (
                active(server) != self.owner
                or server.get_input_focus().focus != window
                or not eligible(field)
                or selection(field) != requested
                or clipboard_owner(server) != self.clipboard
            ):
                raise ValueError("Field changed · copy again")
            for event in (KeyPress, KeyRelease):
                window.send_event(
                    event(
                        time=X.CurrentTime,
                        root=server.screen().root,
                        window=window,
                        child=X.NONE,
                        root_x=0,
                        root_y=0,
                        event_x=0,
                        event_y=0,
                        state=X.ControlMask if text else 0,
                        same_screen=1,
                        detail=code,
                    ),
                    propagate=True,
                )
            server.sync()
            end = start + len(text)
            if not settled(
                lambda: (
                    # The invisible final break sometimes survives deletion of
                    # the last newline. Verify the raw or adjusted delta along
                    # with the exact selection and inserted region.
                    (
                        field.get_character_count() == raw_size + len(text) - count
                        or web_size(field, end) == before + len(text) - count
                    )
                    and selection(field) == (end, end)
                    and (not text or A.Text.get_text(field, start, end) == text)
                )
            ):
                raise ValueError("Browser rejected the edit · copy again")
        finally:
            if text and self.clipboard == clipboard_owner(server):
                examples.clipboard(self.code)
                self.clipboard = clipboard_owner(server)

    def apply(self, server, mode):
        if not self.code:
            return "Copy a Desk snippet first"
        if self.field is None:
            self.start(server, mode)
        if self.mode != mode:
            return "Copy again to switch actions"
        if not self.plan:
            return "Complete · copy to restart"
        field = self.field
        start = self.anchor
        if (
            active(server) != self.owner
            or not eligible(field)
            or selection(field) != self.selection
            or (
                self.region
                and A.Text.get_text(field, start, start + len(self.region))
                != self.region
            )
        ):
            raise ValueError("Field changed · copy again")
        offset, count, value, kind = self.plan[0]
        caret = start + offset
        if not field.is_editable_text():
            self.web_change(server, caret, count, value)
            caret += len(value)
        else:
            if (
                not field.set_caret_offset(caret)
                or not eligible(field)
                or active(server) != self.owner
            ):
                raise ValueError("Editor rejected the caret")
            # Insert first to avoid dropping source if an editor rejects the new text.
            # AT-SPI's Text.insert_text length is a UTF-8 byte count, while all
            # offsets used by Text are Unicode character offsets.
            if value and not field.insert_text(
                caret, value, len(value.encode("utf-8"))
            ):
                raise ValueError("Editor rejected the insertion")
            caret += len(value)
            if count and (
                not eligible(field)
                or active(server) != self.owner
                or A.Text.get_text(field, caret, caret + count)
                != self.region[offset : offset + count]
                or not field.delete_text(caret, caret + count)
            ):
                raise ValueError("Check the selection · copy again")
        new = self.region[:offset] + value + self.region[offset + count :]
        if (
            A.Text.get_text(field, start, start + len(new)) != new
            or not field.set_caret_offset(caret)
            or not eligible(field)
            or active(server) != self.owner
        ):
            raise ValueError("Editor changed text · copy again")
        self.region = new
        self.selection = (caret, caret)
        self.plan.popleft()
        if not self.plan:
            field.set_caret_offset(start + len(new))
            return "Complete"
        return (
            "Typo · press again to repair"
            if kind == "typo"
            else f"{kind.title()} · {len(self.plan)} left"
        )
