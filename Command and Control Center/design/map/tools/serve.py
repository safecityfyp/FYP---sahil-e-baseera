"""Serve the map prototype locally (127.0.0.1 only) with correct MIME types and no caching.

python -I serve.py <folder> [port]
"""
import functools, http.server, sys

EXTRA = {".mjs": "text/javascript", ".js": "text/javascript", ".geojson": "application/geo+json",
         ".json": "application/json", ".css": "text/css", ".svg": "image/svg+xml"}


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **EXTRA}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


if __name__ == "__main__":
    root = sys.argv[1]
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=root))
    print(f"Serving {root} at http://127.0.0.1:{port}/", flush=True)
    srv.serve_forever()
