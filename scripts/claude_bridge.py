"""Lean OpenAI-compatible HTTP bridge over the local Claude CLI (`claude -p`)."""

import argparse
import json
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_ALIASES = {
    "haiku": "haiku",
    "claude-haiku": "haiku",
    "claude-haiku-5-5": "haiku",
    "sonnet": "sonnet",
    "claude-sonnet": "sonnet",
    "claude-sonnet-5-5": "sonnet",
    "opus": "opus",
    "claude-opus": "opus",
    "claude-opus-5-5": "opus",
}


def _split_messages(messages):
    system_parts = []
    turns = []
    for msg in messages or ():
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content)
        if role == "system":
            if content.strip():
                system_parts.append(content.strip())
        else:
            turns.append((role, content))
    sys_prompt = "\n\n".join(system_parts) if system_parts else "Return ONLY the requested JSON."
    if len(turns) == 1 and turns[0][0] == "user":
        user_prompt = turns[0][1]
    else:
        user_prompt = "\n\n".join(f"{r.upper()}: {c}" for r, c in turns)
    return sys_prompt, user_prompt


def make_handler(default_model="haiku", timeout_s=45.0):
    exec_lock = threading.Lock()

    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 60

        def log_message(self, format, *args):
            pass

        def _reply(self, status, data):
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/health":
                return self._reply(200, {"ok": True, "default_model": default_model})
            if self.path == "/v1/models":
                return self._reply(200, {
                    "object": "list",
                    "data": [
                        {"id": "haiku", "object": "model", "owned_by": "claude-cli"},
                        {"id": "sonnet", "object": "model", "owned_by": "claude-cli"},
                    ],
                })
            return self._reply(404, {"error": "unknown route"})

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self._reply(404, {"error": "unknown route"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(size))
            except (ValueError, OSError):
                return self._reply(400, {"error": "invalid JSON body"})

            req_model = str(body.get("model") or default_model)
            cli_model = MODEL_ALIASES.get(req_model, req_model)
            sys_prompt, user_prompt = _split_messages(body.get("messages"))
            script = (
                'exec claude -p --model "$1" --tools "" --no-session-persistence '
                '--setting-sources "" --effort low --output-format json '
                '--system-prompt "$2" "$3"'
            )
            with exec_lock:
                with tempfile.TemporaryDirectory() as workdir:
                    try:
                        proc = subprocess.run(
                            ["bash", "-lc", script, "claude-bridge", cli_model, sys_prompt, user_prompt],
                            cwd=workdir,
                            capture_output=True,
                            text=True,
                            timeout=timeout_s,
                        )
                    except subprocess.TimeoutExpired:
                        return self._reply(502, {"error": "claude cli timed out"})
                    except OSError as exc:
                        return self._reply(502, {"error": f"claude cli launch failed: {exc}"})

            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[:300]
                return self._reply(502, {"error": f"claude cli rc={proc.returncode}: {detail}"})
            try:
                payload = json.loads(proc.stdout)
            except ValueError:
                return self._reply(502, {"error": f"invalid claude json: {proc.stdout[:200]}"})

            content = payload.get("result")
            if not isinstance(content, str) or not content.strip():
                return self._reply(502, {"error": "empty claude result"})
            actual_model = next(iter(payload.get("modelUsage") or {}), cli_model)
            return self._reply(200, {
                "id": f"claude-cli-{int(time.time() * 1000)}",
                "object": "chat.completion",
                "model": actual_model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": payload.get("usage") or {},
            })

    return BridgeHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18934)
    parser.add_argument("--model", default="haiku")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.model, args.timeout))
    print(f"Claude bridge on http://{args.host}:{server.server_port}/v1 (default={args.model})", flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
