"""Writes one page per request and an index. No scripts, and all text escaped:
a spec was written by a model that read a stranger's message."""
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from ..core.models import Event, Request
from ..ports import Store

_CSS = """
:root{color-scheme:light dark;--ink:#1d2430;--dim:#5b6575;--line:#d8dde5;--bg:#fff;--soft:#f4f6f9;--good:#0b7a4b;--bad:#b3261e;--mark:#2456c7}
@media(prefers-color-scheme:dark){:root{--ink:#e6eaf0;--dim:#9aa5b5;--line:#313a47;--bg:#12161c;--soft:#1b212a;--good:#5fd0a0;--bad:#ff8f86;--mark:#8fb1ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}
main{max-width:920px;margin:0 auto;padding:32px 20px 64px}h1{font-size:24px;line-height:1.25;margin:4px 0 8px}h2{font-size:17px;margin:32px 0 8px}
a{color:var(--mark)}.dim{color:var(--dim)}.note{background:var(--soft);padding:10px 14px;border-radius:6px;margin:0 0 24px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th{text-align:left;font-weight:600;color:var(--dim)}
th,td{padding:8px 12px 8px 0;border-bottom:1px solid var(--line);vertical-align:top}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.t{white-space:nowrap;font-variant-numeric:tabular-nums;color:var(--dim)}td.d{min-width:220px;overflow-wrap:anywhere}
.refused,.error,.bad{color:var(--bad)}.decision,.good{color:var(--good)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);padding:14px;border-radius:6px;font:14px/1.5 ui-monospace,Consolas,monospace}
"""
_GOOD = {"released", "announced"}
_BAD = {"needs_human", "build_failed", "rolled_back", "killed", "expired"}


def _page(title: str, body: str, note: str) -> str:
    banner = f'<p class="note">{escape(note)}</p>' if note else ""
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><main>{banner}{body}</main></body></html>")


def _name(req: Request) -> str:
    return req.data.get("spec", {}).get("title") or f"Request {req.id}"


def _state(state: str) -> str:
    css = "good" if state in _GOOD else "bad" if state in _BAD else ""
    return f'<span class="{css}">{escape(state.replace("_", " "))}</span>'


def _after(seconds: float) -> str:
    if seconds < 60:
        return f"+{seconds:.0f} s"
    if seconds < 3600:
        return f"+{seconds / 60:.0f} min"
    return f"+{seconds / 3600:.1f} h"


def _step(name: str) -> str:
    word, _, number = name.partition(":")
    if word == "ask":
        return "message to you"
    return f"{word} {number}".replace("_", " ").strip()


def _detail(event: Event) -> str:
    def show(value):
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    return escape("; ".join(f"{k.replace('_', ' ')}: {show(v)}" for k, v in event.detail.items() if k != "spec_text" and v not in ([], "")))


def _dollars(micro: int) -> str:
    return f"${micro / 1_000_000:.4f}"


def _request_page(req: Request, events: list[Event], note: str) -> str:
    start = events[0].at if events else req.created
    rows = "".join(
        f'<tr><td class="t">{_after(e.at - start)}</td><td class="{escape(e.kind)}">{escape(e.kind)}</td>'
        f'<td>{escape(_step(e.name))}</td><td class="d">{_detail(e)}</td>'
        f'<td class="n">{e.tokens_in + e.tokens_out}</td><td class="n">{_dollars(e.cost_micro)}</td></tr>' for e in events)
    tokens = sum(e.tokens_in + e.tokens_out for e in events)
    cost = sum(e.cost_micro for e in events)
    when = datetime.fromtimestamp(req.created, timezone.utc).strftime("%d %B %Y, %H:%M UTC")
    spec = f"<h2>The approved text</h2><pre>{escape(req.data['spec_text'])}</pre>" if "approved_hash" in req.data else (
        f"<h2>The proposed text</h2><pre>{escape(req.data['spec_text'])}</pre>" if "spec_text" in req.data else "")
    body = (f'<p><a href="index.html">All requests</a></p><h1>{escape(_name(req))}</h1>'
            f'<p class="dim">{_state(req.state)} · received {when} · used {tokens} tokens, {_dollars(cost)}</p>'
            f'{spec}<h2>Every step</h2><div class="scroll"><table><thead><tr><th>Time</th><th>Kind</th><th>What</th><th>Detail</th>'
            f'<th class="n">Tokens</th><th class="n">Cost</th></tr></thead><tbody>{rows}</tbody></table></div>')
    return _page(_name(req), body, note)


def write_pages(store: Store, folder: Path, note: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    rows = ""
    for req in store.all():
        events = store.trace(req.id)
        (folder / f"{req.id}.html").write_text(_request_page(req, events, note), encoding="utf-8")
        rows += (f'<tr><td><a href="{req.id}.html">{escape(_name(req))}</a></td><td>{_state(req.state)}</td>'
                 f'<td>{escape(req.data.get("risk", ""))}</td><td class="n">{len(events)}</td>'
                 f'<td class="n">{_dollars(sum(e.cost_micro for e in events))}</td></tr>')
    refused = len(store.trace(""))
    index = folder / "index.html"
    index.write_text(_page("Requests", (
        '<h1>Requests</h1><div class="scroll"><table><thead><tr><th>Request</th><th>State</th><th>Risk</th><th class="n">Steps</th>'
        f'<th class="n">Cost</th></tr></thead><tbody>{rows}</tbody></table></div>'
        f'<p class="dim">Button presses refused because they were not from the owner: {refused}</p>'), note), encoding="utf-8")
    return index
