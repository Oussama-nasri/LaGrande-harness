# LaGrande harness

Turns player feedback into tested, approved and released changes to
[La Grande](https://github.com/Oussama-nasri/LaGrande), a card game played in
the browser. A person approves every build and every release from their phone.

**Status: phase 1 of 6.** The whole loop runs on one computer with simulated
services. No AI model, GitHub, AWS or Telegram is connected yet, so there are
no accuracy, speed or cost numbers to show. They will appear here once they
have been measured. The full design is in [docs/PLAN.md](docs/PLAN.md).

## Try it

You need Python 3.14 or later, and nothing else.

```
python -m harness demo
```

It plays five stories in a second or two: a request that goes all the way to
release, a duplicate, an attack that fools the model, a release that causes
errors, and the kill switch. Add `--ask` to press the buttons yourself.

Then open `.harness/trace/index.html` to see every step of every request.

```
python -m tests
```

## How it works

```mermaid
flowchart LR
    P[Player feedback] --> T["Triage<br/>reads, cannot act"]
    T --> C["Checks in code<br/>shape, risk, privacy"]
    C --> A{"You approve<br/>the exact text"}
    A --> B["Builder<br/>sees only that text"]
    B --> G["Path guard<br/>and gates"]
    G -->|"failed, up to 3 builds"| B
    G --> M{"You merge<br/>in GitHub"}
    M --> F["Flag: the player who asked,<br/>10%, 50%, everyone"]
    F -->|errors| O[Flag off]
    F --> N{"You approve<br/>notes and reply"}
```

| Folder | What it holds |
|---|---|
| `harness/core` | The rules: states, risk, spec checks, rollout. No network, clock or database |
| `harness/ports.py` | What the harness needs from outside: store, model, messenger, builder, flags |
| `harness/orchestrator.py` | Moves a request from one state to the next, one safe step at a time |
| `harness/adapters/local` | A SQLite store and the simulated services |
| `harness/trace` | The trace pages |
| `tests` | Including attacks, and a crash at every point where the harness touches the outside |

## What the tests check

- **The model is assumed to be fooled.** Its answer can still not reach the
  builder without approval, hide characters, add links, repeat the player's
  words, or lower the risk that the code sees.
- **Approval covers one exact text.** A button works once, for one person, for
  one version of one spec.
- **A crash loses nothing.** A full run is stopped before and after each call to
  the store and to every service, then resumed. Each time there is one build,
  one set of notes and one reply. A phone message may arrive twice, but its
  buttons still work only once.
- **The kill switch wins races.** A build or flag that starts while it is being
  thrown is cancelled or turned off.

These tests use simulated services. They show that the logic holds, not that
the real integrations do. Those come with their own tests in later phases.
