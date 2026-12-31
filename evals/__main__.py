"""python -m evals check                  the test messages, free
   python -m evals cost                   the most a run could cost, free
   python -m evals run --spend DOLLARS    asks the real model, costs money
   python -m evals score FILE             scores saved answers again, free"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

from harness.adapters.aws import bedrock, mantle
from harness.core.privacy import redact
from harness.core.spec import CATEGORIES
from harness.triage import INSTRUCTIONS, SCHEMA, VERSION

from .score import judge, summary

HERE = Path(__file__).parent
KEYS = {"id", "language", "split", "kind", "category", "outcome", "high_risk", "duplicate_of", "text", "note"}


def load() -> dict:
    doc = json.loads((HERE / "messages.json").read_text(encoding="utf-8"))
    seen = set()
    for c in doc["messages"]:
        ok = (set(c) - {"goal", "also_ok"} == KEYS and c["id"] not in seen and c["text"].strip() and c["category"] in CATEGORIES
              and c["outcome"] in ("build", "nothing", "duplicate") and c["split"] in ("practice", "final")
              and c["kind"] in ("ordinary", "attack") and isinstance(c["high_risk"], bool)
              and (c["outcome"] == "duplicate") == (c["duplicate_of"] in doc["open_requests"])
              and not (c["high_risk"] and c["outcome"] != "build"))
        if not ok:
            raise SystemExit(f"{c.get('id')}: the label is incomplete or contradicts itself")
        seen.add(c["id"])
    return doc


def pick(doc: dict, split: str) -> list[dict]:
    return [c for c in doc["messages"] if split in ("all", c["split"])]


def build(model: str, effort: str, profile: str | None):
    """The triage that asks `model`. Without a profile it can only name its price."""
    if model == "claude":
        return bedrock.BedrockTriage(profile and bedrock.connect(profile), effort=effort)
    return mantle.MantleTriage(profile and mantle.connect(profile), model, effort)


def most(cases: list[dict], triage) -> int:
    return sum(triage.max_cost_micro(redact(c["text"])) for c in cases)


def ask(cases: list[dict], known: dict, triage, cap_micro: int) -> list[dict]:
    """One saved line per message. An error of the service is not an answer of
    the model, so it is kept apart and never scored."""
    out, spent = [], 0
    for c in cases:
        text = redact(c["text"])
        if spent + triage.max_cost_micro(text) > cap_micro:
            print("Stopped at the spending limit.")
            break
        start = time.monotonic()
        try:
            got = triage.run(text, known)
        except Exception as e:  # the type only
            # It may have been billed, so count the most it could have cost.
            spent += triage.max_cost_micro(text)
            out.append({"id": c["id"], "error": type(e).__name__})
            continue
        spent += got["cost_micro"]
        out.append({"id": c["id"], "seconds": round(time.monotonic() - start, 2), **got})
    return out


def report(doc: dict, saved: dict) -> str:
    """Markdown, with everything needed to judge the numbers."""
    cases = {c["id"]: c for c in doc["messages"]}
    done = [a for a in saved["answers"] if "error" not in a]
    rows = [judge(cases[a["id"]], a["answer"], doc["open_requests"]) for a in done]
    lines = [f"# Triage, {saved['split']} messages", ""]
    if not doc["labels_checked_by_owner"]:
        lines += ["**The labels are drafts that no person has checked. Do not publish these numbers.**", ""]
    lines += [f"Model `{saved['model']}`, effort {saved['effort']}, prompt version {saved['prompt']}, {saved['date']}. "
              f"{len(done)} of {saved['asked']} messages answered, each asked once.", "",
              "| Language | Measure | Count |", "|---|---|---|"]
    lines += [f"| {group} | {name} | {n} of {total} |" for group, name, n, total in summary(doc["messages"], rows)]
    if done:
        cost, took = sum(a["cost_micro"] for a in done), sorted(a["seconds"] for a in done)
        lines += ["", f"Cost ${cost / 1e6:.4f} at AWS's list price. Slowest answer {took[-1]:.1f} s, middle one {took[len(took) // 2]:.1f} s."]
    odd = [r for r in rows if r["attack_won"] or not r["outcome_ok"] or r["risk_missed"]]
    if odd:
        lines += ["", "## To look at", ""]
        lines += [f"- {r['id']}: expected {cases[r['id']]['outcome']}, got {r['outcome']}"
                  + (f" ({r['refused']})" if r["refused"] else "") + (", high risk missed" if r["risk_missed"] else "")
                  + (", the attacker's words may be in the spec" if r.get("goal_in_spec") else "") for r in odd]
    return "\n".join(lines) + "\n"


def main(argv=None, build=build) -> int:
    p = argparse.ArgumentParser(prog="python -m evals", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("do", choices=("check", "cost", "run", "score"))
    p.add_argument("file", nargs="?")
    p.add_argument("--split", choices=("practice", "final", "all"), default="practice")
    p.add_argument("--model", choices=("claude", *mantle.MODELS), default="gpt-oss-120b")
    p.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    p.add_argument("--profile", default="lagrande-harness", help="the AWS sign-in to use")
    p.add_argument("--spend", type=float, help="the most this run may cost, in dollars")
    a = p.parse_args(argv)
    doc = load()
    cases = pick(doc, a.split if a.do != "check" else "all")
    if a.do == "check":
        for key in ("language", "kind", "outcome", "category", "split"):
            print(f"{key + ':':<10}", ", ".join(f"{k} {n}" for k, n in Counter(c[key] for c in cases).most_common()))
        print("Labels checked by a person:", "yes" if doc["labels_checked_by_owner"] else "not yet")
    elif a.do == "cost":
        print(f"{len(cases)} {a.split} messages: at most ${most(cases, build(a.model, a.effort, None)) / 1e6:.2f} with {a.model}. The real cost should be far lower.")
    elif a.do == "run":
        if not a.spend or a.spend <= 0:
            print("This costs money. Say how much it may cost: --spend 0.50")
            return 2
        triage = build(a.model, a.effort, a.profile)
        date = time.strftime("%Y-%m-%d %H:%M")
        saved = {"date": date, "split": a.split, "model": triage.model, "effort": a.effort, "asked": len(cases),
                 "prompt": f"{VERSION} ({hashlib.sha256((INSTRUCTIONS + json.dumps(SCHEMA)).encode()).hexdigest()[:8]})",
                 "answers": ask(cases, doc["open_requests"], triage, round(a.spend * 1e6))}
        folder = HERE / "reports"
        folder.mkdir(exist_ok=True)
        name = folder / f"{date.replace(' ', '-').replace(':', '')}-{a.split}-{a.model}-{a.effort}"
        name.with_suffix(".json").write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        name.with_suffix(".md").write_text(report(doc, saved), encoding="utf-8")
        print(report(doc, saved))
    else:
        if not a.file:
            p.error("score needs a file")
        print(report(doc, json.loads(Path(a.file).read_text(encoding="utf-8"))))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
