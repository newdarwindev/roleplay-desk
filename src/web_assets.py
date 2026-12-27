"""Allow-listed static files for the panel and the practice library."""

import re
from http.server import ThreadingHTTPServer
from pathlib import Path

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
}

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data: blob:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'none'; frame-src 'none'; frame-ancestors 'none'"
    ),
}


class LocalAssetServer(ThreadingHTTPServer):
    # macOS can reset stylesheet or script requests when the browser opens
    # more connections at once than the system Python default backlog of five.
    request_queue_size = max(32, ThreadingHTTPServer.request_queue_size)

    def __init__(self, handler):
        super().__init__(("127.0.0.1", 0), handler)
        self.host = f"127.0.0.1:{self.server_port}"


def assets(root):
    """Return only the files referenced by index.html and its font CSS."""
    root = Path(root).resolve()
    paths = {"index.html"}
    index_path = (root / "index.html").resolve()
    if not index_path.is_relative_to(root) or not index_path.is_file():
        raise ValueError("Unexpected web asset")
    index = index_path.read_text(encoding="utf-8")
    paths.update(re.findall(r'(?:src|href)="([^"?#]+\.(?:css|js))"', index))
    for name in tuple(paths):
        if name.endswith(".css"):
            css_path = (root / name).resolve()
            if not css_path.is_relative_to(root) or not css_path.is_file():
                raise ValueError("Unexpected web asset")
            css = css_path.read_text(encoding="utf-8")
            for match in re.findall(r"""url\(['"]?([^'")?#]+\.woff2)['"]?\)""", css):
                paths.add(str(Path(name).parent / match))

    for name in paths:
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("Unexpected web asset")
        if path.suffix not in MIME:
            raise ValueError("Unsupported web asset type")
    return paths


class PanelFiles:
    """Serve panel files from a closed allow-list with restrictive headers."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.paths = assets(self.root)

    def serve(self, handler):
        """Serve an exact static path; leave other routes to the caller."""
        request_path = handler.path
        if request_path == "/":
            name = "index.html"
        elif request_path.startswith("/") and request_path.count("/") >= 1:
            name = request_path[1:]
        else:
            return False

        # Exact string membership rejects queries, fragments, encodings, dot
        # segments, and names that are not in the parsed panel graph.
        if not name or name not in self.paths:
            return False

        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            return False
        mime = MIME.get(path.suffix)
        if mime is None:
            return False
        body = path.read_bytes()

        handler.send_response(200)
        handler.send_header("Content-Type", mime)
        handler.send_header("Content-Length", str(len(body)))
        for key, value in SECURITY_HEADERS.items():
            handler.send_header(key, value)
        handler.end_headers()
        if getattr(handler, "command", "GET") != "HEAD":
            handler.wfile.write(body)
        return True
