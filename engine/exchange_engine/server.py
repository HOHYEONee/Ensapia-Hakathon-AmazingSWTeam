"""Local JSON HTTP transport for the analysis engine."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .catalog import DATA
from .contract import InputError, SCHEMAS
from .engine import TradeEngine

MAX_BODY = 65536


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


class AnalysisServer(ThreadingHTTPServer):
    def __init__(self, address, engine):
        self.engine = engine
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(20)
        super().setup()

    def log_message(self, format, *args):
        # The API only needs a status line. Keep caller payloads out of logs.
        pass

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, message, path="$"):
        self.reply(status, {"error": {"path": path, "message": message}})

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
            return
        for name, schema in SCHEMAS.items():
            if self.path == f"/v1/schema/{name}":
                self.reply(200, schema)
                return
        self.error(404, "unknown route")

    def do_POST(self):
        if self.path != "/v1/analyze":
            self.error(404, "unknown route")
            return
        if self.headers.get_content_type() != "application/json":
            self.error(415, "expected application/json")
            return
        if self.headers.get("Transfer-Encoding"):
            self.error(400, "Transfer-Encoding is unsupported")
            return
        try:
            lengths = self.headers.get_all("Content-Length", [])
            length = int(lengths[0]) if len(lengths) == 1 else 0
        except ValueError:
            length = 0
        if length <= 0:
            self.error(400, "a positive Content-Length is required")
            return
        if length > MAX_BODY:
            self.error(413, "request body exceeds 65536 bytes")
            return
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError
            payload = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object,
                                 parse_constant=invalid_constant)
        except (ValueError, TimeoutError, RecursionError):
            self.error(400, "invalid or incomplete UTF-8 JSON")
            return
        try:
            result = self.server.engine.analyze(payload)
        except InputError as exc:
            self.error(400, str(exc), exc.path)
            return
        self.reply(200, result)


def main():
    parser = argparse.ArgumentParser(description="Livly exchange analysis API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--catalog", default=DATA / "orca_items.json")
    parser.add_argument("--knowledge", default=DATA / "knowledge.json")
    args = parser.parse_args()
    engine = TradeEngine.from_files(args.catalog, args.knowledge)
    with AnalysisServer((args.host, args.port), engine) as server:
        print(f"Livly exchange API listening on {server.server_address}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
