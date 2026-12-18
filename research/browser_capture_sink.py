"""Receive actual browser screenshot bytes through a local HTML form, without rerendering."""

import argparse
import base64
import hashlib
import io
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from PIL import Image


def serve(folder, port):
    folder.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = (
                b'<form method="post"><label>Name<input name="name"></label>'
                b'<label>PNG base64<textarea name="data"></textarea></label>'
                b"<button>Save screenshot</button></form>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4 * 1024**2:
                self.send_error(413)
                return
            fields = parse_qs(self.rfile.read(size).decode())
            name = fields.get("name", [""])[0]
            if not re.fullmatch(r"[0-9A-Za-z_-]{1,60}", name):
                self.send_error(400)
                return
            data = base64.b64decode(fields["data"][0], validate=True)
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            path = folder / (name + ".png")
            with path.open("xb") as output:
                output.write(data)
            result = json.dumps(
                {"saved": path.name, "sha256": hashlib.sha256(data).hexdigest()}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(result)

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18522)
    args = parser.parse_args()
    serve(args.dir, args.port)
