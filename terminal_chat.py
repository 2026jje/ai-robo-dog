#!/usr/bin/env python3
"""
Robo-Dog Terminal Chat
======================

A retro, terminal-looking chat UI in your browser. It talks to two backends:

  * claude  -> Claude Opus 5.5 (model "claude-opus-5-5") via the Anthropic API,
               with effort set to "low" (fast + cheap). Needs ANTHROPIC_API_KEY.
  * ollama  -> any local model served by Ollama (http://localhost:11434).

Claude's weights are not distributed, so Ollama cannot run Claude itself;
this app lets you switch between the two from the same terminal window.

Pure Python standard library - no pip installs needed.

Usage:
    export ANTHROPIC_API_KEY=sk-ant-...      # for the claude backend
    python3 terminal_chat.py                 # then open http://localhost:8080

Options (env vars):
    PORT          web port                        (default 8080)
    OLLAMA_HOST   Ollama base URL                 (default http://localhost:11434)
    OLLAMA_MODEL  default Ollama model            (default llama3.2)
    CLAUDE_MODEL  Claude model id                 (default claude-opus-5-5)
    ROBODOG_EFFORT Claude effort level            (default low)
"""

import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.environ.get("ROBODOG_EFFORT", "low")
SYSTEM_PROMPT = "You are ROBO-DOG, a helpful AI companion. Keep answers concise."


# --------------------------------------------------------------------------
# Backends: each yields text chunks as they stream in
# --------------------------------------------------------------------------

def stream_claude(messages):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        yield "[error] ANTHROPIC_API_KEY is not set on the server."
        return
    body = {
        "model": CLAUDE_MODEL,
        "max_tokens": 4096,
        "system": SYSTEM_PROMPT,
        "messages": messages,
        "stream": True,
        "output_config": {"effort": CLAUDE_EFFORT},
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        },
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:])
            if event.get("type") == "content_block_delta":
                delta = event.get("delta", {})
                if delta.get("type") == "text_delta":
                    yield delta.get("text", "")
            elif event.get("type") == "error":
                yield f"\n[error] {event.get('error', {}).get('message')}"


def stream_ollama(messages, model):
    body = {
        "model": model or OLLAMA_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
        "stream": True,
    }
    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/chat",
        data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            if not raw.strip():
                continue
            chunk = json.loads(raw)
            if "error" in chunk:
                yield f"[error] {chunk['error']}"
                return
            yield chunk.get("message", {}).get("content", "")
            if chunk.get("done"):
                return


def list_ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=3) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception:
        return []


# --------------------------------------------------------------------------
# Web server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the console quiet
        pass

    def _send(self, code, ctype, data):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE.encode())
        elif self.path == "/api/info":
            info = {
                "claude_model": CLAUDE_MODEL,
                "claude_effort": CLAUDE_EFFORT,
                "claude_ready": bool(os.environ.get("ANTHROPIC_API_KEY")),
                "ollama_host": OLLAMA_HOST,
                "ollama_default": OLLAMA_MODEL,
                "ollama_models": list_ollama_models(),
            }
            self._send(200, "application/json", json.dumps(info).encode())
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        if self.path != "/api/chat":
            return self._send(404, "text/plain", b"not found")
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length) or b"{}")
        messages = req.get("messages", [])
        backend = req.get("backend", "claude")

        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def write(text):
            if text:
                data = text.encode()
                self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

        try:
            gen = (stream_ollama(messages, req.get("model"))
                   if backend == "ollama" else stream_claude(messages))
            for piece in gen:
                write(piece)
        except urllib.error.HTTPError as e:
            write(f"[error] HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")
        except urllib.error.URLError as e:
            hint = " (is `ollama serve` running?)" if backend == "ollama" else ""
            write(f"[error] connection failed: {e.reason}{hint}")
        except Exception as e:  # noqa: BLE001
            write(f"[error] {e}")
        finally:
            self.wfile.write(b"0\r\n\r\n")


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ROBO-DOG TERMINAL</title>
<link href="https://fonts.googleapis.com/css2?family=VT323&display=swap" rel="stylesheet">
<style>
  :root { --fg:#33ff66; --dim:#1f9e40; --bg:#050a05; --user:#9dffb5; --err:#ff5555; }
  * { box-sizing: border-box; }
  html, body { margin:0; height:100%; background:#000; }
  body { display:flex; align-items:center; justify-content:center; padding:16px;
         font-family:'VT323', 'Courier New', monospace; font-size:22px; color:var(--fg); }
  .screen { position:relative; width:100%; max-width:1000px; height:100%; max-height:760px;
            background:radial-gradient(ellipse at center, #0b1a0b 0%, var(--bg) 75%);
            border:2px solid #143d1e; border-radius:18px; overflow:hidden;
            box-shadow:0 0 40px rgba(51,255,102,.15), inset 0 0 80px rgba(0,0,0,.8);
            display:flex; flex-direction:column; }
  .screen::after { content:""; position:absolute; inset:0; pointer-events:none;
            background:repeating-linear-gradient(0deg, rgba(0,0,0,.25) 0 1px, transparent 1px 3px);
            animation:flicker 4s infinite; }
  @keyframes flicker { 0%,100%{opacity:.9} 50%{opacity:1} 52%{opacity:.8} }
  .bar { display:flex; justify-content:space-between; gap:12px; padding:6px 14px;
         border-bottom:1px solid #143d1e; color:var(--dim); font-size:18px; flex-wrap:wrap; }
  #out { flex:1; overflow-y:auto; padding:14px 18px; white-space:pre-wrap; word-wrap:break-word;
         text-shadow:0 0 6px rgba(51,255,102,.6); }
  .u { color:var(--user); } .sys { color:var(--dim); } .err { color:var(--err); }
  .line { display:flex; padding:8px 18px 14px; gap:8px; align-items:center;
          text-shadow:0 0 6px rgba(51,255,102,.6); }
  #in { flex:1; background:transparent; border:none; outline:none; color:var(--fg);
        font:inherit; caret-color:var(--fg); text-shadow:inherit; }
  .cursor { display:inline-block; width:.6em; background:var(--fg); animation:blink 1s steps(1) infinite; }
  @keyframes blink { 50% { opacity:0 } }
  #out::-webkit-scrollbar { width:8px } #out::-webkit-scrollbar-thumb { background:#143d1e }
</style>
</head>
<body>
<div class="screen">
  <div class="bar"><span>ROBO-DOG OS v1.0</span><span id="status">booting...</span></div>
  <div id="out"></div>
  <div class="line"><span id="prompt">&gt;</span><input id="in" autocomplete="off" autofocus spellcheck="false"></div>
</div>
<script>
const out = document.getElementById('out'), input = document.getElementById('in');
const statusEl = document.getElementById('status'), promptEl = document.getElementById('prompt');
let backend = 'claude', ollamaModel = '', info = {}, history = [], busy = false;
const cmdHistory = []; let cmdIdx = 0;

function print(text, cls) {
  const span = document.createElement('span');
  if (cls) span.className = cls;
  span.textContent = text;
  out.appendChild(span); out.scrollTop = out.scrollHeight; return span;
}
function updateStatus() {
  const label = backend === 'claude'
    ? `${info.claude_model} [effort:${info.claude_effort}]${info.claude_ready ? '' : ' (NO KEY)'}`
    : `ollama:${ollamaModel}`;
  statusEl.textContent = label;
  promptEl.textContent = (backend === 'claude' ? 'opus' : 'ollama') + '>';
}

const HELP = `Commands:
  /claude            use Claude Opus 5.5 (effort: low)
  /ollama [model]    use a local Ollama model
  /models            list installed Ollama models
  /clear             clear screen and conversation
  /help              show this help
`;

function command(line) {
  const [cmd, ...args] = line.trim().split(/\s+/);
  switch (cmd) {
    case '/help': print(HELP, 'sys'); break;
    case '/clear': out.innerHTML = ''; history = []; print('memory wiped.\n', 'sys'); break;
    case '/claude': backend = 'claude'; history = []; print(`switched to ${info.claude_model} (effort ${info.claude_effort}).\n`, 'sys'); break;
    case '/ollama': backend = 'ollama'; history = [];
      if (args[0]) ollamaModel = args[0];
      print(`switched to ollama:${ollamaModel}.\n`, 'sys'); break;
    case '/models':
      fetch('/api/info').then(r => r.json()).then(i => {
        info = i;
        print(i.ollama_models.length ? i.ollama_models.map(m => '  ' + m).join('\n') + '\n'
          : `no models found at ${i.ollama_host} (try: ollama pull llama3.2)\n`, 'sys');
      }); break;
    default: print(`unknown command: ${cmd}. type /help\n`, 'err');
  }
  updateStatus();
}

async function send(text) {
  busy = true;
  history.push({ role: 'user', content: text });
  const span = print('', '');
  const cursor = document.createElement('span'); cursor.className = 'cursor'; cursor.innerHTML = '&nbsp;';
  out.appendChild(cursor);
  let reply = '';
  try {
    const res = await fetch('/api/chat', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ backend, model: ollamaModel, messages: history }) });
    const reader = res.body.getReader(), dec = new TextDecoder();
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      reply += dec.decode(value, { stream: true });
      span.textContent = reply;
      if (reply.startsWith('[error]')) span.className = 'err';
      out.scrollTop = out.scrollHeight;
    }
  } catch (e) { reply = '[error] ' + e; span.textContent = reply; span.className = 'err'; }
  cursor.remove(); print('\n\n');
  if (reply && !reply.startsWith('[error]')) history.push({ role: 'assistant', content: reply });
  else history.pop();
  busy = false; input.focus();
}

input.addEventListener('keydown', e => {
  if (e.key === 'ArrowUp' && cmdIdx > 0) { input.value = cmdHistory[--cmdIdx]; e.preventDefault(); }
  else if (e.key === 'ArrowDown') { cmdIdx = Math.min(cmdIdx + 1, cmdHistory.length); input.value = cmdHistory[cmdIdx] || ''; }
  if (e.key !== 'Enter' || busy) return;
  const text = input.value.trim(); input.value = '';
  if (!text) return;
  cmdHistory.push(text); cmdIdx = cmdHistory.length;
  print(promptEl.textContent + ' ' + text + '\n', 'u');
  text.startsWith('/') ? command(text) : send(text);
});
document.querySelector('.screen').addEventListener('click', () => input.focus());

const BOOT = [
  '   __      ROBO-DOG TERMINAL',
  '  /  \\__   ------------------',
  ' (    @\\___  neural link .......... OK',
  ' /         O  bark module .......... OK',
  '/   (_____/   treat dispenser ...... OK',
  '/_____/   U',
  '',
];
(async () => {
  for (const l of BOOT) { print(l + '\n', 'sys'); await new Promise(r => setTimeout(r, 70)); }
  info = await (await fetch('/api/info')).json();
  ollamaModel = info.ollama_default;
  print(`claude: ${info.claude_model} effort=${info.claude_effort} ${info.claude_ready ? '[ready]' : '[set ANTHROPIC_API_KEY]'}\n`, info.claude_ready ? 'sys' : 'err');
  print(`ollama: ${info.ollama_host} - ${info.ollama_models.length} model(s) found\n`, 'sys');
  if (!info.claude_ready && info.ollama_models.length) { backend = 'ollama'; ollamaModel = info.ollama_models[0]; }
  print('type /help for commands.\n\n', 'sys');
  updateStatus();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    print(f"ROBO-DOG terminal running at http://localhost:{PORT}  (Ctrl+C to quit)")
    try:
        ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nbye!")
