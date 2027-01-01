"""A loopback-only OpenAI-compatible model stand-in for the 02#2 egress check (02 §5.11). Standard library only.

Binds 127.0.0.1 on a free port, writes the port to --port-file, answers GET /v1/models and streams one fixed chat
completion for POST .../chat/completions, and appends one line per request to --log. No key is checked and none is
needed: the caller passes a synthetic one. It never opens an outbound connection.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "deepseek-v4-pro"
MODELS = (MODEL, "egress-model")  # the runner pins egress-model, as the green exec harness pins its model
REPLY = "loopback-7f3a91"  # not in any prompt the runner sends, so an echo cannot pass


def _chunk(delta: dict, finish: str | None, usage: dict | None = None) -> bytes:
    body = {"id": "chatcmpl-egress", "object": "chat.completion.chunk", "model": MODEL,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    if usage:
        body["usage"] = usage
    return f"data: {json.dumps(body)}\n\n".encode()


def handler(log: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            with log.open("a", encoding="utf-8") as out:
                out.write(f"{self.command} {self.path}\n")

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/").endswith("/models"):
                body = json.dumps({"object": "list", "data": [{"id": name, "object": "model"} for name in MODELS]}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("content-length") or 0)
            self.rfile.read(length)
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self.send_error(404)
                return
            body = (_chunk({"content": REPLY}, None)
                    + _chunk({}, "stop", {"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10})
                    + b"data: [DONE]\n\n")
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(body)))
            self.send_header("connection", "close")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-file", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler(args.log))
    args.port_file.write_text(str(server.server_address[1]), encoding="utf-8")
    server.serve_forever()


if __name__ == "__main__":
    main()
