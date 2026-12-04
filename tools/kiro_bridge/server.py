#!/usr/bin/env python3
"""Kiro bridge: an OpenAI-compatible endpoint backed by Kiro model calls.

The room already knows how to drive a seat from a chat-completions endpoint
(`gateway.agent --model X --model-port N` -> `gateway.hosted.model_choice`).
This process is that endpoint, with AWS Kiro's credits behind it: it turns each
request into one headless `kiro-cli chat --no-interactive` call with every tool
group disabled, so the model can answer but cannot touch the host.

    python3 tools/kiro_bridge/server.py                 # 127.0.0.1:8796
    python3 tools/kiro_bridge/server.py --model claude-haiku-5.5 --port 8796

Then seat a player against it:

    .venv/bin/python -m gateway.agent --seat-file seat.json \
        --model kiro-qwen3-coder-next --model-port 8796 --chat --name Marrow

Endpoints (loopback only):
    POST /v1/chat/completions   OpenAI shape
    GET  /v1/models             the Kiro catalogue with credit multipliers
    GET  /healthz               liveness plus the last call
    GET  /stats                 ledger aggregates

Why a shim and not a new bot: `gateway/hosted.model_choice` already constrains
the model to a legal action menu, folds table talk into the same reply and
falls back to the heuristic policy on timeout, off-menu or malformed output.
None of that has to be reinvented here.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEDGER = ROOT / "data" / "kiro-bridge" / "ledger.jsonl"
SESSION_DIR = Path.home() / ".kiro" / "sessions" / "cli"

# A headless kiro call is an agent turn, so the prompt has to be unambiguous
# about scope: answer, do not act.
WRAPPER = (
    "You are answering one API request on behalf of a poker bot. "
    "You have no tools and must not try to use any. Do not narrate, do not "
    "explain, do not ask questions. Reply with only the exact output the "
    "request asks for, and nothing else.\n\n"
)


def kiro_binary() -> str:
    found = shutil.which("kiro-cli") or shutil.which("kiro")
    if not found:
        raise RuntimeError("kiro-cli is not on PATH")
    return found


class Busy(Exception):
    """Every worker is in use; the caller should play its heuristic instead."""


class Ledger:
    """Append-only record of what the bridge spent.

    The numbers here are deliberately conservative: Kiro publishes a
    *multiplier* per model, not a per-token credit schedule, so the honest
    aggregate is calls, multiplier-weighted call units and estimated tokens.
    We do not invent a credit figure.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.calls = 0
        self.failures = 0
        self.units = 0.0
        self.tokens = 0
        self.latency_ms = []

    def record(self, *, ok, model, multiplier, tokens_in, tokens_out, ms, error=None) -> None:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "model": model,
            "ok": bool(ok),
            "ms": int(ms),
            "multiplier": multiplier,
            "units": round(multiplier, 4) if ok else 0.0,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
        }
        if error:
            entry["error"] = str(error)[:200]
        with self.lock:
            self.calls += 1
            if ok:
                self.units += multiplier
                self.tokens += tokens_in + tokens_out
                self.latency_ms.append(int(ms))
                self.latency_ms = self.latency_ms[-200:]
            else:
                self.failures += 1
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")

    def stats(self) -> dict:
        with self.lock:
            lat = sorted(self.latency_ms) or [0]
            return {
                "calls": self.calls,
                "failures": self.failures,
                "multiplier_units": round(self.units, 3),
                "tokens_est": self.tokens,
                "latency_ms_p50": lat[len(lat) // 2],
                "latency_ms_max": lat[-1],
                "ledger": str(self.path),
                "note": ("units = sum of the Kiro credit multiplier per completed call; "
                         "Kiro publishes multipliers, not a per-token credit schedule"),
            }


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)


class KiroRunner:
    """One headless kiro-cli call, with the session file it leaves cleaned up."""

    def __init__(self, model: str, timeout: float = 18.0, binary: str | None = None):
        self.model = model
        self.timeout = timeout
        self.binary = binary or kiro_binary()

    def _sessions(self) -> set[str]:
        try:
            return {p.name for p in SESSION_DIR.glob("*.json")}
        except OSError:
            return set()

    def _prune(self, before: set[str]) -> None:
        """Delete only the sessions this call created; never touch older ones."""
        for path in SESSION_DIR.glob("*.json"):
            if path.name not in before:
                try:
                    path.unlink()
                except OSError:
                    pass

    def run(self, prompt: str, timeout: float | None = None) -> str:
        before = self._sessions()
        cmd = [self.binary, "chat", "--no-interactive", "--model", self.model, "--trust-tools="]
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                  timeout=timeout or self.timeout, cwd="/tmp")
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"kiro-cli did not answer inside {timeout or self.timeout:.0f}s")
        finally:
            self._prune(before)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:300]
            raise RuntimeError(f"kiro-cli exit {proc.returncode}: {detail}")
        answer = _strip_ansi(proc.stdout).strip()
        if not answer:
            raise RuntimeError("kiro-cli returned an empty answer")
        return answer


class Bridge:
    def __init__(self, model: str, ledger: Ledger, runner=None, workers: int = 6,
                 timeout: float = 18.0, multipliers: dict | None = None):
        self.model = model
        self.ledger = ledger
        self.runner = runner or KiroRunner(model, timeout=timeout)
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.slots = threading.Semaphore(workers)
        self.timeout = timeout
        self.multipliers = multipliers or {}
        self.started = time.time()
        self.last = None

    def multiplier(self) -> float:
        return float(self.multipliers.get(self.model.split("/")[-1], 1.0))

    def catalogue(self) -> list[dict]:
        try:
            proc = subprocess.run([kiro_binary(), "chat", "--list-models", "--format", "json"],
                                  capture_output=True, text=True, timeout=30)
            models = json.loads(proc.stdout)["models"]
        except Exception:  # noqa: BLE001 - catalogue is decoration, not a dependency
            return []
        return [{"id": m["model_id"], "object": "model", "owned_by": "kiro",
                 "credit_multiplier": m.get("rate_multiplier")} for m in models]

    def prompt_for(self, body: dict) -> str:
        parts = [WRAPPER]
        for message in body.get("messages") or []:
            role = str(message.get("role", "user")).upper()
            content = message.get("content")
            if isinstance(content, list):  # OpenAI allows content parts
                content = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
            parts.append(f"<{role}>\n{content}\n</{role}>\n")
        return "\n".join(parts)

    def _observation_budget(self, prompt: str) -> float | None:
        """The turn clock the caller was given, if the prompt carries one.

        `gateway.hosted.model_choice` bounds its own socket wait but cannot tell
        us to stop; without this the subprocess outlives the turn and spends a
        credit on a decision nobody can use.
        """
        match = re.search(r'"time_remaining_ms"\s*:\s*(\d+)', prompt)
        if not match:
            return None
        seconds = int(match.group(1)) / 1000.0 - 1.0
        return seconds if seconds > 0 else None

    def complete(self, body: dict, budget: float | None = None) -> tuple[dict, int]:
        if not self.slots.acquire(blocking=False):
            raise Busy("all bridge workers are busy; fall back for this turn")
        try:
            return self._complete(body, budget)
        finally:
            self.slots.release()

    def _complete(self, body: dict, budget: float | None = None) -> tuple[dict, int]:
        prompt = self.prompt_for(body)
        started = time.monotonic()
        # The caller may declare how long it can wait (`timeout_s` in the body,
        # or the budget argument); never spend more than it said.
        if budget is None:
            declared = body.get("timeout_s")
            if isinstance(declared, (int, float)) and declared > 0:
                budget = float(declared)
        observed = self._observation_budget(prompt)
        timeout = self.timeout
        for cap in (budget, observed):
            if cap:
                timeout = min(timeout, cap)
        try:
            answer = self.runner.run(prompt, timeout=timeout)
        except TimeoutError as exc:
            self.ledger.record(ok=False, model=self.model, multiplier=self.multiplier(),
                               tokens_in=_tokens(prompt), tokens_out=0,
                               ms=(time.monotonic() - started) * 1000, error=exc)
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as a 502 to the caller
            self.ledger.record(ok=False, model=self.model, multiplier=self.multiplier(),
                               tokens_in=_tokens(prompt), tokens_out=0,
                               ms=(time.monotonic() - started) * 1000, error=exc)
            raise
        ms = (time.monotonic() - started) * 1000
        self.ledger.record(ok=True, model=self.model, multiplier=self.multiplier(),
                           tokens_in=_tokens(prompt), tokens_out=_tokens(answer), ms=ms)
        self.last = {"at": time.strftime("%H:%M:%S"), "ms": int(ms), "chars": len(answer)}
        reply = {
            "id": f"chatcmpl-kiro-{int(time.time() * 1000)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": self.model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": answer}}],
            "usage": {"prompt_tokens": _tokens(prompt), "completion_tokens": _tokens(answer),
                      "total_tokens": _tokens(prompt) + _tokens(answer)},
        }
        return reply, int(ms)


class Handler(BaseHTTPRequestHandler):
    bridge: Bridge = None  # set in main()
    verbose = False

    server_version = "dmh-kiro-bridge/1"

    def log_message(self, format, *args):  # noqa: A002 - base signature
        if self.verbose:
            sys.stderr.write("%s\n" % (format % args))

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/healthz", "/health"):
            bridge = self.bridge
            self._send(200, {"ok": True, "model": bridge.model,
                             "uptime_s": round(time.time() - bridge.started),
                             "last": bridge.last, "stats": bridge.ledger.stats()})
            return
        if path in ("/stats", "/v1/stats"):
            self._send(200, self.bridge.ledger.stats())
            return
        if path in ("/v1/models", "/models"):
            models = self.bridge.catalogue()
            self._send(200, {"object": "list", "data": models or [
                {"id": self.bridge.model, "object": "model", "owned_by": "kiro"}]})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path not in ("/v1/chat/completions", "/chat/completions"):
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": {"message": "bad JSON", "type": "invalid_request_error"}})
            return
        if length > 65536:
            self._send(413, {"error": {"message": "body too large", "type": "invalid_request_error"}})
            return
        if body.get("stream"):
            self._send(400, {"error": {"message": "streaming is not supported; send stream:false",
                                       "type": "invalid_request_error"}})
            return
        if not body.get("messages"):
            self._send(400, {"error": {"message": "messages[] is required",
                                       "type": "invalid_request_error"}})
            return
        # The caller may declare how long it can wait; never exceed it.
        budget = None
        raw_budget = body.get("timeout_s")
        if isinstance(raw_budget, (int, float)) and raw_budget > 0:
            budget = float(raw_budget)
        try:
            reply, _ms = self.bridge.complete(body, budget=budget)
        except Busy as exc:
            self._send(429, {"error": {"message": str(exc), "type": "busy"}})
            return
        except TimeoutError as exc:
            self._send(504, {"error": {"message": str(exc), "type": "timeout"}})
            return
        except Exception as exc:  # noqa: BLE001 - the caller falls back to heuristics
            self._send(502, {"error": {"message": str(exc)[:300], "type": "upstream_error"}})
            return
        self._send(200, reply)


class Server(ThreadingHTTPServer):
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenAI-compatible Kiro bridge")
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--host", default="127.0.0.1",
                        help="loopback only by default; this spends credits")
    parser.add_argument("--model", default="qwen3-coder-next")
    parser.add_argument("--timeout", type=float, default=18.0,
                        help="hard cap per call, seconds")
    parser.add_argument("--workers", type=int, default=6, help="concurrent kiro calls")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--multipliers", type=Path,
                        help="JSON map of model id -> credit multiplier (default: ask kiro-cli)")
    parser.add_argument("--list-models", action="store_true", help="print the catalogue and exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    ledger = Ledger(args.ledger)
    bridge = Bridge(args.model, ledger, workers=args.workers, timeout=args.timeout)
    if args.list_models:
        for entry in bridge.catalogue():
            print(f"{entry['id']:<24} x{entry['credit_multiplier']}")
        return
    bridge.multipliers = {m["id"]: m.get("credit_multiplier") or 1.0 for m in bridge.catalogue()}
    if args.multipliers and args.multipliers.exists():
        bridge.multipliers.update(json.loads(args.multipliers.read_text()))

    Handler.bridge = bridge
    Handler.verbose = args.verbose
    server = Server((args.host, args.port), Handler)
    print(f"kiro bridge on http://{args.host}:{args.port}/v1  model={args.model} "
          f"multiplier={bridge.multiplier():g}")
    print(f"ledger: {ledger.path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
