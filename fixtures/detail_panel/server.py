"""Local FixtureApp. Truth belongs to evaluation, never the observation backend."""

import argparse
import json
import random
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--scenario",
        choices=["normal", "retry", "no-event", "transient"],
        default="normal",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--truth", type=Path, default=Path("artifacts/fixture-truth.jsonl")
    )
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rows = ["A", "B", "C"]
    rng.shuffle(rows)
    config = {
        "rows": rows,
        "delay_ms": rng.randint(600, 2500),
        "scenario": args.scenario,
        "seed": args.seed,
        "button_first": rng.choice([True, False]),
    }
    html = (
        Path(__file__)
        .with_name("index.html")
        .read_text()
        .replace("__CONFIG__", json.dumps(config))
    ).encode()
    args.truth.parent.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            if self.path != "/truth":
                self.send_error(404)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16_384:
                self.send_error(413)
                return
            try:
                event = json.loads(self.rfile.read(size))
                if not isinstance(event, dict):
                    raise TypeError("truth must be an object")
            except (TypeError, ValueError, UnicodeDecodeError):
                self.send_error(400)
                return
            record = {
                "seed": args.seed,
                "scenario": args.scenario,
                "server_monotonic_ns": time.monotonic_ns(),
                "client": event,
            }
            with args.truth.open("a") as output:
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(
        f"FixtureApp http://127.0.0.1:{server.server_port} seed={args.seed} scenario={args.scenario}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
