"""The cloud version on your own computer: python -m harness rehearse

The real door and the real worker, with a list instead of the queues, SQLite
instead of DynamoDB, a page instead of Telegram and a fixed answer instead of
the model. Free, and nothing leaves this computer.
"""
import json
import os
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..adapters.local.simulated import ScriptedTriage, answer
from ..adapters.local.store import SqliteStore
from ..adapters.telegram import Telegram
from . import door, worker

OWNER = "1"
SCRIPT = [("", answer("Simulated request", "A player wrote something. No model read it.", "Nothing: this answer is always the same.",
                      ["The owner sees this text"], ["Nothing arrives"], ["client_ui"]))]
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Rehearsal</title>
<style>body{font:16px/1.5 system-ui;max-width:62rem;margin:2rem auto;padding:0 1rem;display:grid;gap:2rem;grid-template-columns:repeat(auto-fit,minmax(18rem,1fr))}
textarea{width:100%;box-sizing:border-box;font:inherit}button{font:inherit;margin:.3rem .3rem 0 0}pre{white-space:pre-wrap;font:inherit;border:1px solid #999;border-radius:8px;padding:.7rem}</style>
<section><h1>The player</h1><textarea id="text" rows="5">The hint button is too small on my phone</textarea><br>
<button id="send">Send</button><button id="again">Send the same one again</button><p id="said" role="status"></p></section>
<section><h1>Your phone</h1><button data-cmd="/status">/status</button><button data-cmd="/stop">/stop</button>
<button data-cmd="/stop" data-as="2">/stop, as a stranger</button><p id="toast" role="status"></p><div id="phone"></div></section>
<script>
const id=()=>crypto.randomUUID(),player=id();let last=id();
const post=(path,body)=>fetch(path,{method:"POST",body:JSON.stringify(body)});
async function feedback(){const r=await post("/feedback",{id:last,player,text:text.value});said.textContent="The door answered "+r.status;show()}
send.onclick=()=>{last=id();feedback()};again.onclick=feedback;
const tap=(o)=>post("/as-telegram",o).then(show);
document.querySelectorAll("[data-cmd]").forEach(b=>b.onclick=()=>tap({text:b.dataset.cmd,who:b.dataset.as||"1"}));
async function show(){const p=await(await fetch("/phone")).json();toast.textContent=p.toast;phone.replaceChildren(...p.messages.map(m=>{
const d=document.createElement("div"),t=document.createElement("pre");t.textContent=m.text;d.append(t);
for(const [label,code] of m.buttons){const b=document.createElement("button");b.textContent=label;b.onclick=()=>tap({code,who:"1"});d.append(b)}return d}))}
show()</script></html>"""


class ScreenTelegram(Telegram):
    def __init__(self):
        self.messages, self.toast = [], ""

    def call(self, method, **fields):
        if method == "answerCallbackQuery":
            self.toast = fields["text"]
        else:
            rows = fields.get("reply_markup", {}).get("inline_keyboard", [])
            self.messages.insert(0, {"text": fields["text"], "buttons": [(b["text"], b["callback_data"]) for row in rows for b in row]})


def server(port: int, folder: Path, origins: str = "") -> ThreadingHTTPServer:
    here = f"http://localhost:{port}"
    settings = {"webhook-secret": secrets.token_urlsafe(), "owner": OWNER, "telegram-token": ""}
    os.environ |= {"ORIGINS": ",".join(filter(None, (here, origins))), "CAP_MICRO": "3000000"}
    bot, store, triage, turn = ScreenTelegram(), SqliteStore(folder / "rehearsal.db"), ScriptedTriage(SCRIPT), threading.Lock()
    door.setting = worker.setting = settings.__getitem__
    worker.table, worker.model, worker.Telegram = lambda: store, lambda: triage, lambda token: bot

    def put(queue, job):
        with turn:
            worker.handler({"Records": [{"body": json.dumps(job)}]}, None)
    door.put = put

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body=b"", kind="application/json"):
            self.send_response(status)
            origin = self.headers.get("Origin")
            if origin in os.environ["ORIGINS"].split(","):  # what API Gateway does on AWS
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Headers", "content-type")
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.reply(204)

        def do_GET(self):
            match self.path:
                case "/":
                    self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
                case "/phone":
                    self.reply(200, json.dumps({"messages": bot.messages, "toast": bot.toast}).encode())
                case _:
                    self.reply(404)

        def do_POST(self):
            body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100_000)).decode(errors="replace")
            path, headers = self.path, {k.lower(): v for k, v in self.headers.items()}
            if path == "/as-telegram" and headers.get("origin") == here:  # writes what Telegram would send
                tap = json.loads(body)
                who = {"id": int(tap["who"])}
                body = json.dumps({"callback_query": {"id": "q", "from": who, "message": {"chat": who}, "data": tap["code"]}} if "code" in tap
                                  else {"message": {"from": who, "chat": who, "text": tap["text"]}})
                path, headers = "/telegram", {door.SECRET_HEADER: settings["webhook-secret"]}
            answer = door.handler({"routeKey": f"POST {path}", "headers": headers, "body": body})
            self.reply(answer["statusCode"], answer["body"].encode())

        def log_message(self, *args): ...

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def run(port: int, origins: str) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, server(port, Path(folder), origins) as http:
        print(f"Open http://localhost:{port} and press Ctrl+C here when you are done.")
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
