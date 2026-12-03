#!/usr/bin/env python3
"""Dead Man's Hand voice studio: audition the room's voices and keep the clips.

A single-file local web app. It lists the six personas, speaks any line in the
voice assigned to each, and saves every take under data/voice-clips/<persona>/
so the good ones survive for the next video.

    python3 tools/voice_studio/app.py            # http://127.0.0.1:8791
    python3 tools/voice_studio/app.py --port 9000 --open

Engines:
  edge    edge-tts neural voices (needs network, best quality)
  espeak  espeak-ng (offline, robotic, useful for timing a read)

No third-party Python packages. ffmpeg converts the neural MP3 to WAV so the
clips are one format.
"""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
STUDIO = Path(__file__).resolve().parent
VOICES = STUDIO / "voices.json"
CLIPS = ROOT / "data" / "voice-clips"
AVATARS = ROOT / "web" / "public" / "avatars"
MAX_CHARS = 600

_LOCK = threading.Lock()
_VOICE_CACHE: dict = {"at": 0.0, "voices": []}


# --------------------------------------------------------------------------
# configuration
# --------------------------------------------------------------------------

def load_voices() -> dict:
    return json.loads(VOICES.read_text(encoding="utf-8"))


def save_voices(data: dict) -> None:
    VOICES.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    # the Hermes environment ships edge-tts even when PATH does not
    for base in Path.home().glob(".hermes/installs/*/environments/*/venv/bin"):
        candidate = base / name
        if candidate.exists():
            return str(candidate)
    return None


def voice_catalogue() -> list[dict]:
    """The engine's English voices, cached for an hour."""
    if _VOICE_CACHE["voices"] and time.time() - _VOICE_CACHE["at"] < 3600:
        return _VOICE_CACHE["voices"]
    binary = find_binary("edge-tts")
    voices: list[dict] = []
    if binary:
        try:
            res = subprocess.run([binary, "--list-voices"], capture_output=True, text=True, timeout=30)
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[0].startswith(("en-US", "en-GB", "en-AU", "en-IE")):
                    continue
                name = parts[0]
                gender = parts[1] if len(parts) > 1 else ""
                voices.append({"id": name, "gender": gender,
                               "label": f"{name.split('-')[-1].replace('Neural', '')} ({name.split('-')[1]}, {gender[:4]})"})
        except Exception:  # noqa: BLE001 - the page falls back to free text
            voices = []
    _VOICE_CACHE.update({"at": time.time(), "voices": voices})
    return voices


def clip_dir(slug: str) -> Path:
    path = CLIPS / slug
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_clips(slug: str) -> list[dict]:
    folder = CLIPS / slug
    if not folder.exists():
        return []
    out = []
    for wav in sorted(folder.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True):
        out.append({
            "file": f"{slug}/{wav.name}",
            "name": wav.name,
            "kb": round(wav.stat().st_size / 1024),
            "at": time.strftime("%H:%M:%S", time.localtime(wav.stat().st_mtime)),
            "seconds": duration(wav),
        })
    return out


def duration(path: Path) -> float:
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        return 0.0
    res = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)],
                         capture_output=True, text=True)
    try:
        return round(float(res.stdout.strip()), 2)
    except ValueError:
        return 0.0


def slugify(text: str, limit: int = 28) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (cleaned[:limit] or "line").strip("-")


# --------------------------------------------------------------------------
# speech
# --------------------------------------------------------------------------

def speak_espeak(text: str, voice: str, target: Path) -> None:
    binary = find_binary("espeak-ng")
    if not binary:
        raise RuntimeError("espeak-ng is not installed")
    # espeak wants a short voice name: en-GB -> en-gb, otherwise female/male
    short = "en-gb" if voice.startswith("en-GB") else "en-us"
    res = subprocess.run([binary, "-v", short, "-s", "160", "-w", str(target), text],
                         capture_output=True, text=True)
    if res.returncode != 0 or not target.exists():
        raise RuntimeError(f"espeak-ng failed: {res.stderr.strip()[:200]}")


def _signed(value: str, unit: str) -> str:
    """edge-tts insists on a sign: 0% and 0Hz are rejected, +0% and +0Hz are fine."""
    value = (value or f"0{unit}").strip()
    if not value.startswith(("+", "-")):
        value = f"+{value}"
    return value


def speak_edge(text: str, voice: str, rate: str, pitch: str, target: Path) -> None:
    binary = find_binary("edge-tts")
    if not binary:
        raise RuntimeError("edge-tts is not installed")
    ffmpeg = find_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed to convert the neural audio")
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "take.mp3"
        rate, pitch = _signed(rate, "%"), _signed(pitch, "Hz")
        res = subprocess.run([binary, "--voice", voice, f"--rate={rate}",
                              f"--pitch={pitch}", "--text", text,
                              "--write-media", str(mp3)],
                             capture_output=True, text=True, timeout=90)
        if res.returncode != 0 or not mp3.exists():
            raise RuntimeError(f"edge-tts failed: {(res.stderr or res.stdout).strip()[:200]}")
        conv = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(mp3),
                               "-ac", "1", "-ar", "24000", str(target)],
                              capture_output=True, text=True)
        if conv.returncode != 0 or not target.exists():
            raise RuntimeError(f"ffmpeg failed: {conv.stderr.strip()[:200]}")


def synthesize(persona: dict, text: str, engine: str) -> Path:
    # One file per line: re-speaking the same words replaces the take instead of
    # littering the library with duplicates.
    target = clip_dir(persona["slug"]) / f"{slugify(text)}.wav"
    with _LOCK:
        if engine == "espeak":
            speak_espeak(text, persona["voice"], target)
        else:
            speak_edge(text, persona["voice"], persona.get("rate", "0%"),
                       persona.get("pitch", "0Hz"), target)
    return target


# --------------------------------------------------------------------------
# page
# --------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Voice studio · Dead Man's Hand</title>
<style>
  :root { --steel:#121615; --steel2:#1a211f; --steel3:#222b28; --line:#34423d;
          --bone:#eae3d2; --dim:#b0a996; --teal:#7fb5a6; --teal-b:#a2d6c7;
          --blood:#b53830; --amber:#dda640; --mono: ui-monospace, Menlo, Consolas, monospace; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--steel); color:var(--bone);
         font-family: Georgia, serif; }
  header { padding:26px 28px 14px; border-bottom:1px solid var(--line); display:flex;
           align-items:baseline; gap:18px; flex-wrap:wrap; }
  h1 { margin:0; font-size:22px; letter-spacing:.4px; }
  header p { margin:0; color:var(--dim); font-size:13px; }
  .engines { margin-left:auto; display:flex; gap:8px; align-items:center; font-family:var(--mono);
             font-size:11px; color:var(--dim); }
  select, input, textarea, button { font-family:inherit; font-size:13px; color:var(--bone);
      background:var(--steel2); border:1px solid var(--line); border-radius:6px; padding:7px 9px; }
  button { cursor:pointer; }
  button:hover { border-color:var(--teal); }
  button.primary { background:linear-gradient(140deg,var(--teal-b),var(--teal)); color:#0f1513;
      border:0; font-weight:600; }
  main { padding:20px 28px 60px; display:grid; gap:16px;
         grid-template-columns:repeat(auto-fill,minmax(430px,1fr)); }
  .card { background:var(--steel2); border:1px solid var(--line); border-radius:12px;
          padding:14px; display:flex; flex-direction:column; gap:10px; }
  .card-head { display:flex; align-items:center; gap:12px; }
  .avatar { width:52px; height:52px; border-radius:50%; object-fit:cover;
            border:1px solid var(--teal); box-shadow:0 0 14px rgba(127,181,166,.3); }
  .who { display:flex; flex-direction:column; gap:2px; }
  .name { font-size:17px; }
  .style { font-family:var(--mono); font-size:10px; letter-spacing:1.2px;
           text-transform:uppercase; color:var(--teal); }
  .voice { font-family:var(--mono); font-size:10px; color:var(--dim); }
  .voice-pick { max-width:190px; font-size:11px; padding:4px 6px; }
  textarea { resize:vertical; min-height:62px; line-height:1.4; }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  .row.right { margin-left:auto; }
  .hint { font-family:var(--mono); font-size:10px; color:var(--dim); }
  audio { width:100%; height:32px; }
  .clips { display:flex; flex-direction:column; gap:6px; max-height:190px; overflow:auto; }
  .clip { display:flex; align-items:center; gap:8px; font-family:var(--mono); font-size:10px;
          color:var(--dim); border-top:1px solid var(--line); padding-top:6px; }
  .clip audio { flex:1; height:28px; }
  .clip button { padding:3px 6px; font-size:10px; }
  .err { color:#e06a62; font-family:var(--mono); font-size:11px; }
  .toast { position:fixed; right:20px; bottom:20px; background:var(--steel3);
           border:1px solid var(--teal); padding:9px 13px; border-radius:8px;
           font-family:var(--mono); font-size:11px; opacity:0; transition:opacity .25s; }
  .toast.show { opacity:1; }
</style></head>
<body>
<header>
  <h1>Dead Man's Hand · voice studio</h1>
  <p>Audition the six, keep the takes that work. Clips land in data/voice-clips/.</p>
  <div class="engines">
    <label for="engine">engine</label>
    <select id="engine">
      <option value="edge">edge-tts neural</option>
      <option value="espeak">espeak-ng offline</option>
    </select>
    <span id="count"></span>
  </div>
</header>
<main id="grid"></main>
<div class="toast" id="toast"></div>
<script>
const el = (tag, cls, text) => { const n = document.createElement(tag);
  if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
let PERSONAS = [];

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.remove('show'), 2600);
}

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function clipRow(clip) {
  const row = el('div', 'clip');
  row.append(el('span', '', `${clip.at} · ${clip.seconds}s · ${clip.kb}kB`));
  const audio = el('audio'); audio.controls = true; audio.preload = 'none';
  audio.src = `/clips/${clip.file}`;
  row.append(audio);
  const del = el('button', '', 'delete');
  del.onclick = async () => { await api('/api/delete', {file: clip.file}); refresh(); toast('deleted'); };
  row.append(del);
  return row;
}

function card(p) {
  const wrap = el('section', 'card');
  const head = el('div', 'card-head');
  const voiceSelect = el('select', 'voice-pick');
  (window.VOICES || []).forEach((v) => {
    const opt = el('option', '', v.label); opt.value = v.id;
    if (v.id === p.voice) opt.selected = true;
    voiceSelect.append(opt);
  });
  const manual = el('option', '', p.voice + ' (current)'); manual.value = p.voice;
  if (!(window.VOICES || []).some((v) => v.id === p.voice)) voiceSelect.prepend(manual);
  voiceSelect.onchange = () => setVoice(p, {voice: voiceSelect.value});
  const img = el('img', 'avatar'); img.src = `/avatars/${p.avatar}`; img.alt = '';
  head.append(img);
  const who = el('div', 'who');
  who.append(el('span', 'name', p.name), el('span', 'style', p.style),
             el('span', 'voice', `${p.voice} · ${p.rate} / ${p.pitch}`));
  head.append(who);
  head.append(voiceSelect);
  const right = el('div', 'row right');
  const fast = el('button', '', 'faster');
  fast.onclick = () => setVoice(p, {rate: bump(p.rate, 4)});
  const slow = el('button', '', 'slower');
  slow.onclick = () => setVoice(p, {rate: bump(p.rate, -4)});
  right.append(slow, fast);
  head.append(right);
  wrap.append(head);

  const text = el('textarea'); text.value = p.line;
  wrap.append(text);

  const row = el('div', 'row');
  const speak = el('button', 'primary', 'Speak');
  const save = el('button', '', 'Speak + save');
  const alt = el('button', '', 'alt line');
  speak.onclick = () => run(p, text.value, true, false);
  save.onclick = () => run(p, text.value, true, true);
  alt.onclick = () => { text.value = text.value === p.line ? p.alt : p.line; };
  row.append(speak, save, alt);
  wrap.append(row);

  const player = el('audio'); player.controls = true; player.style.display = 'none';
  wrap.append(player);
  wrap.append(el('div', 'err', ''));

  const clips = el('div', 'clips');
  (p.clips || []).forEach((c) => clips.append(clipRow(c)));
  wrap.append(clips);

  wrap._player = player;
  wrap._text = text;
  wrap._err = wrap.querySelector('.err');
  return wrap;
}

function bump(rate, by) {
  const n = parseInt(rate || '0', 10) + by;
  return `${n > 0 ? '+' : ''}${n}%`;
}

async function setVoice(p, patch) {
  const data = await api('/api/voice', {slug: p.slug, ...patch});
  toast(`${p.name}: ${data.voice} · ${data.rate}`);
  refresh();
}

async function run(p, text, play, save) {
  const cards = [...document.querySelectorAll('.card')];
  const idx = PERSONAS.findIndex((x) => x.slug === p.slug);
  const node = cards[idx];
  node._err.textContent = '';
  try {
    const engine = document.getElementById('engine').value;
    const data = await api('/api/tts', {slug: p.slug, text, engine, save});
    node._player.style.display = 'block';
    node._player.src = `${data.url}?t=${Date.now()}`;
    if (play) node._player.play().catch(() => {});
    toast(`${p.name}: ${data.seconds}s${save ? ' · saved' : ''}`);
    refresh();
  } catch (err) {
    node._err.textContent = err.message;
  }
}

async function refresh() {
  const data = await api('/api/personas');
  PERSONAS = data.personas;
  const grid = document.getElementById('grid');
  grid.innerHTML = '';
  PERSONAS.forEach((p) => grid.append(card(p)));
  const total = PERSONAS.reduce((n, p) => n + (p.clips || []).length, 0);
  document.getElementById('count').textContent = `${total} clips saved`;
}

async function boot() {
  try {
    const data = await api('/api/voices');
    window.VOICES = data.voices || [];
  } catch (err) { window.VOICES = []; }
  refresh();
}
boot();
</script>
</body></html>
"""


# --------------------------------------------------------------------------
# server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "dmh-voice-studio/1"

    def log_message(self, format, *args):  # noqa: A002 - matches the base signature
        pass

    def log_request(self, *args):  # keep the terminal readable
        pass

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._bytes(200, PAGE.encode(), "text/html; charset=utf-8")
            return
        if path == "/api/voices":
            self._json(200, {"voices": voice_catalogue()})
            return
        if path == "/api/personas":
            data = load_voices()
            for p in data["personas"]:
                p["clips"] = list_clips(p["slug"])
            self._json(200, data)
            return
        if path.startswith("/avatars/"):
            name = Path(unquote(path.split("/", 2)[2])).name
            target = AVATARS / name
            if target.exists():
                self._bytes(200, target.read_bytes(), "image/jpeg")
            else:
                self._json(404, {"error": "no avatar"})
            return
        if path.startswith("/clips/"):
            rel = unquote(path.split("/clips/", 1)[1])
            target = (CLIPS / rel).resolve()
            if CLIPS.resolve() in target.parents and target.suffix == ".wav" and target.exists():
                self._bytes(200, target.read_bytes(), "audio/wav")
            else:
                self._json(404, {"error": "no clip"})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "bad JSON"})
            return

        data = load_voices()
        by_slug = {p["slug"]: p for p in data["personas"]}

        if path == "/api/voice":
            persona = by_slug.get(body.get("slug"))
            if persona is None:
                self._json(404, {"error": "unknown persona"})
                return
            for key in ("voice", "rate", "pitch"):
                if isinstance(body.get(key), str) and body[key].strip():
                    persona[key] = body[key].strip()
            save_voices(data)
            self._json(200, persona)
            return

        if path == "/api/tts":
            persona = by_slug.get(body.get("slug"))
            if persona is None:
                self._json(404, {"error": "unknown persona"})
                return
            text = (body.get("text") or persona["line"]).strip()[:MAX_CHARS]
            if not text:
                self._json(400, {"error": "nothing to say"})
                return
            engine = body.get("engine") if body.get("engine") in ("edge", "espeak") else "edge"
            try:
                target = synthesize(persona, text, engine)
            except Exception as exc:  # noqa: BLE001 - surfaced to the page
                self._json(500, {"error": str(exc)})
                return
            rel = f"{persona['slug']}/{target.name}"
            self._json(200, {"url": f"/clips/{rel}", "file": rel,
                             "seconds": duration(target), "engine": engine})
            return

        if path == "/api/delete":
            rel = str(body.get("file") or "")
            target = (CLIPS / rel).resolve()
            if CLIPS.resolve() in target.parents and target.exists():
                target.unlink()
                self._json(200, {"deleted": rel})
            else:
                self._json(404, {"error": "no such clip"})
            return

        self._json(404, {"error": "not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--open", action="store_true", help="open the page in a browser")
    args = parser.parse_args()

    CLIPS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}/"
    print(f"voice studio on {url}")
    print(f"clips: {CLIPS}")
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
