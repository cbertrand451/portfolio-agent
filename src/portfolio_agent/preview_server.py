"""A loopback-only, immutable allowlisted preview snapshot; never a deployment server."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .pages import CSP, PageError, read_package

TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
    ".txt": "text/plain",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
}


def preview_server(directory, port=8765):
    _, payloads = read_package(directory)
    return snapshot_server(payloads, port)


def snapshot_server(payloads, port=8765, *, csp=CSP):
    if type(port) is not int or not 0 <= port <= 65535:
        raise PageError("preview_invalid_port")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, head=False):
            allowed = {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }
            if self.headers.get("Host", "").casefold() not in allowed:
                path, body, status = "", b"Loopback host required", 403
            else:
                path = urlsplit(self.path).path
                path = "index.html" if path == "/" else path.removeprefix("/")
                body = payloads.get(path)
                status = 200 if body is not None else 404
                body = body if body is not None else b"Not found"
            self.send_response(status)
            suffix = "." + path.rsplit(".", 1)[-1]
            self.send_header(
                "Content-Type",
                (TYPES.get(suffix, "text/plain") if path in payloads else "text/plain")
                + "; charset=utf-8",
            )
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", csp)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def do_GET(self):
            self.respond()

        def do_HEAD(self):
            self.respond(head=True)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.payloads = payloads
    return server


def serve(directory, port=8765):
    with preview_server(directory, port) as server:
        print(
            json.dumps(
                {"url": f"http://127.0.0.1:{server.server_port}/", "publication_authorized": False}
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.2)
