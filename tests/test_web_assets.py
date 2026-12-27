"""Static route allow-list and response policy tests."""

import io
import tempfile
import unittest
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path

from scripts.companion import LocalServer
from scripts.practice import web_server
from src.web_assets import PanelFiles, assets


class Reply:
    def __init__(self, path, command="GET"):
        self.path = path
        self.command = command
        self.status = None
        self.headers = {}
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.headers[key] = value

    def end_headers(self):
        pass


class PanelFilesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "vendor").mkdir()
        (self.root / "index.html").write_text(
            '<link rel="stylesheet" href="vendor/site.css">'
            '<script src="vendor/app.js"></script>',
            encoding="utf-8",
        )
        (self.root / "vendor/site.css").write_text(
            "@font-face{src:url('./font.woff2')}", encoding="utf-8"
        )
        (self.root / "vendor/app.js").write_text("window.ready=true", encoding="utf-8")
        (self.root / "vendor/font.woff2").write_bytes(b"font-bytes")
        (self.root / "package.json").write_text("{}", encoding="utf-8")
        (self.root / ".package-lock.json").write_text("{}", encoding="utf-8")
        self.files = PanelFiles(self.root)

    def test_assets_follows_only_panel_and_css_references(self):
        self.assertEqual(
            assets(self.root),
            {
                "index.html",
                "vendor/site.css",
                "vendor/app.js",
                "vendor/font.woff2",
            },
        )

    def test_local_views_accept_a_burst_of_initial_asset_requests(self):
        # Two tabs can request their styles and scripts before the first
        # iteration of the server loop. A dropped stylesheet breaks the view.
        with (
            LocalServer(None, self.root) as panel,
            web_server(self.root / "db") as practice,
        ):
            for server, paths in [
                (
                    panel,
                    ["/", "/vendor/site.css", "/vendor/app.js", "/vendor/font.woff2"],
                ),
                (
                    practice,
                    ["/practice.css", "/practice.js", "/review.js", "/session.js"],
                ),
            ]:
                with self.subTest(view=type(server).__name__), ExitStack() as cleanup:
                    self.assertEqual(server.server_address[0], "127.0.0.1")
                    server.timeout = 2
                    pending = []
                    for path in paths * 2:
                        client = HTTPConnection(server.host, timeout=3)
                        cleanup.callback(client.close)
                        client.request("GET", path)
                        pending.append(client)
                    for client in pending:
                        server.handle_request()
                        with client.getresponse() as response:
                            self.assertEqual(response.status, 200)
                            self.assertTrue(response.read())

    def test_root_and_allow_listed_assets_have_explicit_headers(self):
        expected = {
            "/": ("text/html; charset=utf-8", b"<link"),
            "/vendor/site.css": ("text/css; charset=utf-8", b"font.woff2"),
            "/vendor/app.js": ("text/javascript; charset=utf-8", b"window.ready"),
            "/vendor/font.woff2": ("font/woff2", b"font-bytes"),
        }
        for request_path, (mime, content) in expected.items():
            with self.subTest(path=request_path):
                reply = Reply(request_path)
                self.assertTrue(self.files.serve(reply))
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.headers["Content-Type"], mime)
                self.assertEqual(
                    reply.headers["Content-Length"], str(len(reply.wfile.getvalue()))
                )
                self.assertIn(content, reply.wfile.getvalue())
                self.assertEqual(reply.headers["Cache-Control"], "no-store")
                self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(reply.headers["Referrer-Policy"], "no-referrer")

    def test_csp_is_self_only_and_disallows_framing(self):
        reply = Reply("/")
        self.files.serve(reply)
        csp = reply.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertIn("style-src 'self' 'unsafe-inline'", csp)
        self.assertIn("img-src 'self' data: blob:", csp)
        self.assertIn("font-src 'self' data: blob:", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("frame-src 'none'", csp)
        self.assertNotIn("http:", csp)
        self.assertNotIn("https:", csp)

    def test_unknown_query_and_traversal_paths_are_not_handled(self):
        for request_path in (
            "/package.json",
            "/.package-lock.json",
            "/vendor/app.js?x=1",
            "/vendor/app.js#fragment",
            "/../package.json",
            "/%2e%2e/package.json",
            "//vendor/app.js",
        ):
            with self.subTest(path=request_path):
                reply = Reply(request_path)
                self.assertFalse(self.files.serve(reply))
                self.assertIsNone(reply.status)
                self.assertFalse(reply.headers)
                self.assertEqual(reply.wfile.getvalue(), b"")

    def test_head_returns_headers_without_body(self):
        reply = Reply("/vendor/app.js", "HEAD")
        self.assertTrue(self.files.serve(reply))
        self.assertEqual(reply.status, 200)
        self.assertEqual(
            reply.headers["Content-Length"], str(len(b"window.ready=true"))
        )
        self.assertEqual(reply.wfile.getvalue(), b"")

    def test_rejects_missing_or_escaping_references(self):
        (self.root / "index.html").write_text('<script src="missing.js"></script>')
        with self.assertRaises(ValueError):
            assets(self.root)

        outside = self.root.parent / (self.root.name + "-secret.js")
        outside.write_text("secret", encoding="utf-8")
        self.addCleanup(outside.unlink, missing_ok=True)
        (self.root / "vendor/escape.js").symlink_to(outside)
        (self.root / "index.html").write_text(
            '<script src="vendor/escape.js"></script>'
        )
        with self.assertRaises(ValueError):
            assets(self.root)

        outside_css = self.root.parent / (self.root.name + "-secret.css")
        outside_css.write_text("body{background:red}", encoding="utf-8")
        self.addCleanup(outside_css.unlink, missing_ok=True)
        (self.root / "vendor/escape.css").symlink_to(outside_css)
        (self.root / "index.html").write_text('<link href="vendor/escape.css">')
        with self.assertRaises(ValueError):
            assets(self.root)


if __name__ == "__main__":
    unittest.main()
