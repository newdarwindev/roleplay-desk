"""Small GTK controls used by the Linux X11 accessibility integration test."""

import json
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

path = Path(sys.argv[1])
window = Gtk.Window(title="Roleplay Desk test fields")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=20)
window.add(box)
entry = Gtk.Entry()
entry.set_name("editable-entry")
box.pack_start(entry, False, False, 0)
text = Gtk.TextView()
text.set_name("editable-text")
box.pack_start(text, True, True, 0)
password = Gtk.Entry()
password.set_name("password-entry")
password.set_visibility(False)
box.pack_start(password, False, False, 0)
readonly = Gtk.Entry()
readonly.set_name("read-only-entry")
readonly.set_editable(False)
box.pack_start(readonly, False, False, 0)
terminal = Gtk.TextView()
terminal.set_name("terminal-like-view")
terminal.set_editable(False)
box.pack_start(terminal, True, True, 0)


def write(*_):
    buf = text.get_buffer()
    path.write_text(
        json.dumps(
            {
                "entry": entry.get_text(),
                "text": buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True),
                "password": password.get_text(),
                "readonly": readonly.get_text(),
            }
        )
    )


entry.connect("changed", write)
text.get_buffer().connect("changed", write)
password.connect("changed", write)
readonly.connect("changed", write)
window.connect("destroy", Gtk.main_quit)
window.set_default_size(620, 420)
# The first state file signals readiness to the X11 driver.
window.connect("map-event", write)
window.show_all()
entry.grab_focus()
Gtk.main()
