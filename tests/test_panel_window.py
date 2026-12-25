"""Panel lookup, retry and activation behavior without a live X server."""

import json
import os
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import rich_panel, workspace


def xlib_stubs():
    xlib = ModuleType("Xlib")
    xlib.X = SimpleNamespace(AnyPropertyType=0)
    xlib.Xatom = SimpleNamespace(CARDINAL=6, WINDOW=33)
    error = ModuleType("Xlib.error")
    error.BadWindow = type("BadWindow", (Exception,), {})
    return {"Xlib": xlib, "Xlib.error": error}


class PanelWindowTests(unittest.TestCase):
    def test_lookup_uses_only_the_panel_helper_even_when_not_yet_visible(self):
        with patch.object(
            workspace, "read", side_effect=["", "0x00000012 2\n"]
        ) as read:
            self.assertIsNone(rich_panel.find_window())
            self.assertEqual(rich_panel.find_window(), ["0x00000012", "2"])
        lookup = call(
            "/usr/bin/python3", "-B", workspace.__file__, "--find-panel", timeout=10
        )
        self.assertEqual(read.call_args_list, [lookup, lookup])

    def test_window_closed_during_scan_cannot_steal_focus(self):
        server = Mock()
        stubs = xlib_stubs()
        window = server.create_resource_object.return_value
        window.get_wm_class.side_effect = stubs["Xlib.error"].BadWindow
        with (
            patch.dict(sys.modules, stubs),
            patch.object(workspace, "request") as request,
        ):
            self.assertFalse(workspace.activate_panel(server, 0x123, 2))
        request.assert_not_called()
        server.sync.assert_not_called()

    def test_watcher_ignores_unrelated_events_and_never_changes_user_focus(self):
        stubs = xlib_stubs()
        xlib = stubs["Xlib"]
        xlib.XK = Mock()
        xlib.display = Mock()
        xlib.X = SimpleNamespace(
            PropertyNotify=28, PropertyChangeMask=1 << 22, KeyPress=2, KeyRelease=3
        )
        stubs["Xlib.error"].XError = Exception
        stubs["src.linux_field"] = Mock()
        with patch.dict(sys.modules, stubs):
            shortcut = runpy.run_module("src.shortcut")
        server = xlib.display.Display.return_value
        panel = server.create_resource_object.return_value
        server.intern_atom.return_value = 7
        events = [
            SimpleNamespace(type=28, window=Mock(), atom=7),
            SimpleNamespace(type=28, window=panel, atom=8),
            SimpleNamespace(type=28, window=panel, atom=7),
            SimpleNamespace(type=28, window=panel, atom=7),
        ]
        server.pending_events.side_effect = lambda: len(events)
        server.next_event.side_effect = lambda: events.pop(0)
        channel = Mock()
        channel.recv.side_effect = [b'{"watch":"0x12","desktop":"2"}', b""]
        ready = [([channel], [], [])] + [([server], [], [])] * len(events)
        ready.append(([channel], [], []))
        with (
            patch.dict(shortcut, register=Mock(return_value={})),
            patch.object(shortcut["select"], "select", side_effect=ready),
            patch.object(Path, "write_text"),
            patch.object(workspace, "panel_desktop", side_effect=[2, 0, 2]) as desktop,
            patch.object(workspace, "request") as request,
        ):
            shortcut["listen"](channel)
        server.create_resource_object.assert_called_once_with("window", 0x12)
        panel.change_attributes.assert_called_once_with(event_mask=1 << 22)
        self.assertEqual(desktop.call_args_list, [call(server, panel)] * 3)
        request.assert_called_once_with(server, panel, "_NET_WM_DESKTOP", 2, 2)
        server.flush.assert_called_once_with()
        server.close.assert_called_once_with()

    def test_waits_for_a_usable_marker_instead_of_activating_a_stale_window(self):
        marker = Mock()
        server = Mock()
        item = {"window": "0x123", "desktop": "1", "pid": os.getpid()}
        marker.read_text.side_effect = [
            FileNotFoundError(),
            "{",
            json.dumps(item | {"pid": 0}),
            json.dumps(item),
            json.dumps(item | {"window": "0x456"}),
        ]
        with (
            patch.object(workspace.time, "sleep") as delay,
            patch.object(
                workspace, "activate_panel", side_effect=[False, True]
            ) as activate,
        ):
            self.assertTrue(workspace.activate_registered(server, marker))
        self.assertEqual(delay.call_count, 4)
        self.assertEqual(
            activate.call_args_list, [call(server, 0x123, 1), call(server, 0x456, 1)]
        )

    def test_activation_is_bounded_when_the_display_stays_unavailable(self):
        marker = Mock()
        marker.read_text.side_effect = FileNotFoundError
        with (
            patch.object(workspace.time, "monotonic", side_effect=[0, 0, 5.5]),
            patch.object(workspace.time, "sleep") as delay,
        ):
            self.assertFalse(workspace.activate_registered(Mock(), marker))
        delay.assert_called_once_with(0.1)

    def test_place_panel_retries_lookup_and_move_on_same_page(self):
        page = Mock()
        page.is_closed.side_effect = [False, False, False]
        page.wait_for_timeout.side_effect = lambda _: None
        move = Mock(side_effect=[subprocess.TimeoutExpired("wmctrl", 8), None])

        with (
            patch.object(
                rich_panel,
                "find_window",
                side_effect=[
                    subprocess.TimeoutExpired("python3", 10),
                    ["0xabc", "0"],
                    ["0xabc", "1"],
                ],
            ) as find,
            patch.object(workspace, "move", move),
        ):
            result = rich_panel.place_panel(page, "1")

        self.assertEqual(result, "0xabc")
        self.assertEqual(find.call_count, 3)
        self.assertEqual(
            move.call_args_list,
            [call("0xabc", "1"), call("0xabc", "1")],
        )
        self.assertEqual(page.wait_for_timeout.call_count, 2)

    def test_place_panel_stops_when_page_closes(self):
        page = Mock()
        page.is_closed.return_value = False
        page.wait_for_timeout.side_effect = lambda _: setattr(
            page.is_closed, "return_value", True
        )
        with patch.object(rich_panel, "find_window", return_value=None) as find:
            self.assertIsNone(rich_panel.place_panel(page, "1"))
        find.assert_called_once_with()
        page.wait_for_timeout.assert_called_once_with(1000)

    def test_panel_identity_requires_class_title_and_desktop(self):
        server = Mock()
        server.intern_atom.side_effect = lambda name: {
            "_NET_WM_NAME": 1,
            "_NET_WM_DESKTOP": 2,
        }[name]
        window = Mock()
        window.get_wm_class.return_value = ("chromium", "RoleplayDeskDisplay")
        window.get_full_property.side_effect = [
            Mock(value="Roleplay Desk · Workspace".encode()),
            Mock(value=[3]),
        ]

        with patch.dict(sys.modules, xlib_stubs()):
            self.assertEqual(workspace.panel_desktop(server, window), 3)
        window.get_full_property.assert_has_calls([call(1, 0), call(2, 6)])

        window.get_wm_class.return_value = ("chromium", "OtherApp")
        with patch.dict(sys.modules, xlib_stubs()):
            self.assertIsNone(workspace.panel_desktop(server, window))
        window.get_wm_class.return_value = ("chromium", "RoleplayDeskDisplay")
        window.get_full_property.reset_mock()
        window.get_full_property.side_effect = [Mock(value=b"A browser tab")]
        with patch.dict(sys.modules, xlib_stubs()):
            self.assertIsNone(workspace.panel_desktop(server, window))

    def test_find_panel_checks_newest_clients_first_and_skips_other_desktops(self):
        server = Mock()
        root = server.screen.return_value.root
        root.get_full_property.return_value = Mock(value=[10, 20, 30])
        server.intern_atom.return_value = 4
        server.create_resource_object.side_effect = lambda _kind, xid: xid

        with (
            patch.dict(sys.modules, xlib_stubs()),
            patch.object(workspace, "panel_desktop", side_effect=[None, 5]) as identify,
        ):
            self.assertEqual(workspace.find_panel(server), ("0x00000014", "5"))

        self.assertEqual(identify.call_args_list, [call(server, 30), call(server, 20)])

    def test_activation_moves_to_registered_desktop_and_requests_focus(self):
        server = Mock()
        window = Mock()
        server.create_resource_object.return_value = window

        with (
            patch.object(workspace, "keep_on_desktop", return_value=True),
            patch.object(workspace, "request") as request,
        ):
            self.assertTrue(workspace.activate_panel(server, 0x123, 2))

        self.assertEqual(server.create_resource_object.call_args, call("window", 0x123))
        self.assertEqual(
            request.call_args_list,
            [
                call(
                    server,
                    server.screen.return_value.root,
                    "_NET_CURRENT_DESKTOP",
                    2,
                    0,
                ),
                call(server, window, "_NET_ACTIVE_WINDOW", 2, 0),
            ],
        )
        server.sync.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
