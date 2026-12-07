"""Browser mode: serves the same UI + Python API over http://127.0.0.1:8765 (no native window).

Useful for development, or if WebView2 is unavailable. File dialogs are not available here.
"""
import json
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from main import Api, Watcher, UI  # noqa: E402
from store import Store  # noqa: E402

store = Store()
watcher = Watcher(store)
watcher.start()
api = Api(store, watcher)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=os.path.dirname(UI), **kw)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        fn = getattr(api, name, None)
        if name.startswith("_") or not callable(fn):
            self.send_error(404)
            return
        try:
            body = json.dumps(fn(*args)).encode()
            self.send_response(200)
        except Exception as e:
            body = json.dumps({"error": str(e)}).encode()
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
