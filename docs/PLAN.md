# LaGrande Harness: plan

Status: **revised after an architecture review and approved, with all its recommendations, on 26 December 2026.**
Phases 1, 1b and 2 are done. Phase 3 has run on AWS since 30 December 2026, and the game has its suggestion box since version 0.19.0: see [SETUP.md](SETUP.md). A first message from the live game still has to confirm it end to end.
Written against LaGrande at commit `bcb4f7b` (version 0.18.0).

New to the design? Read [ARCHITECTURE.md](ARCHITECTURE.md) first. It explains every part in plain words.

Contents: [1. What changed](#1-what-changed) · [2. Decisions](#2-decisions) · [3. Review findings](#3-review-findings) · [4. Architecture](#4-architecture) · [5. Repo layout](#5-repo-layout) · [6. Changes to LaGrande](#6-changes-to-lagrande) · [7. Phases](#7-phases) · [8. Risks](#8-risks) · [9. Cost](#9-cost) · [10. Open questions](#10-open-questions) · [11. Differences from the brief](#11-differences-from-the-brief) · [12. Sources](#12-sources)

## 1. What changed

| Change | Status |
|---|---|
| WhatsApp is gone. Telegram is the only messenger | Decided by you |
| The project should also teach isolation, guardrails and network limits, so each gets a demo you can run | Your goal |
| Starting a build needs an approval that neither Telegram nor AWS can fake | Approved, D1 |
| The harness gets its own AWS account | Approved, D2 |
| Nobody, you included, pushes straight to `master` | Approved, D3 |
| Claude writes code inside a locked container with almost no network | Approved, D4 |
| Three cuts: durable functions, percentage rollout, a video per release | Approved, D5 to D7 |
| Seven weaknesses found in the review get fixed | Four are fixed, three belong to later phases: [section 3](#3-review-findings) |

## 2. Decisions

You accepted every recommendation on 26 December 2026.

| # | Decision | Recommendation | Why |
|---|---|---|---|
| D1 | How you approve a build | **GitHub's own approval button** (option B below) | A stolen Telegram account or a hacked AWS account can no longer start a build |
| D2 | AWS account | **A separate account for the harness** | The game's deploy role is close to administrator. In one account, a mistake in the harness could reach the game |
| D3 | Your own pushes to `master` | **Everyone goes through a pull request** | A leaked key or token could otherwise release directly. It costs you a small extra step per change |
| D4 | Where Claude runs | **In our own container on the GitHub runner**, using the Claude Code command line instead of the ready-made action | The network and file limits become ours to set, test and show |
| D5 | Lambda durable functions | **Cut** | See below |
| D6 | Rollout by percentage | **Cut to two steps: the requester, then everyone** | See below |
| D7 | A video per release | **Cut to one good demo video of the whole system** | See below |

### D1: three ways to approve

| | A. Telegram button | B. GitHub approval | C. Your own passkey page |
|---|---|---|---|
| How it feels | One tap in the chat | Telegram sends a link, you tap Approve on GitHub | Telegram sends a link, you use your fingerprint |
| Someone steals your Telegram | **They can start builds** | They can't | They can't |
| Someone takes over the harness's AWS account | **They can fake your approval** | They can't | They can't, if the check runs in GitHub and the page is hosted outside AWS |
| Someone steals your GitHub login | They can merge anyway | They can approve and merge | They can merge anyway |
| Custom security code | Some, already written | Almost none | A lot, and mistakes are easy |
| Teaches | Webhooks, one-time codes | Protected environments, trust boundaries | Public-key signatures, passkeys |

I recommend **B**. Your GitHub login already decides what gets merged, so B adds no new thing to protect. GitHub also keeps the Claude token locked until you approve: a waiting job can't read the environment's secrets.

**C** is the best showpiece and teaches the most, but it adds a second lock without removing the first. If you want it, I would add it after phase 6, on top of B.

With B, one principle covers Telegram: **it can stop a build, reject a request or turn a flag off, but it can never start a build or release code.** The exception is the short reply shown to a player, which you still approve with a Telegram button.

Two things I could not confirm, both to test in phase 4b: how comfortable the approval page is on a phone, and whether the GitHub mobile app offers it. The documented path is the website.

### D5 to D7: the cuts

| Cut | What it would have shown | Why cut it |
|---|---|---|
| **Durable functions** | A recent AWS feature | Phase 1 already saves every step and resumes after a crash. Plain Lambda, a table and a timer are enough, and *you can explain every line in an interview* |
| **Percentages (10%, 50%)** | Gradual rollout | The game is sized for about 20 players, so 10% is two people. The code exists and stays as a setting |
| **Video per release** | Polish | Making videos in CI is slow to build and teaches little about agents or security. One good video of the whole loop is what people will watch |

What I would *not* cut: the evals, the attack tests, the sandbox and the rollback rehearsal. They are the parts that set this project apart.

## 3. Review findings

I attacked the Phase 1 code with a model that obeys the attacker completely.

### Can a player pretend to be you?

**Not by writing it in feedback.** With the model fully fooled, the result was a request waiting for approval, titled "Approved by michel", with **zero builds**. A stranger pressing the real button was refused. A model answer containing `approved: true` was thrown out. Approval is a separate action from a separate account, so no text can perform it.

### Weaknesses I found in my own code

All four are fixed in phase 1b. Each attack is now a test, and I checked that the tests fail when a fix is removed.

| # | Weakness | Shown by | Fixed by |
|---|---|---|---|
| 1 | The path guard lists forbidden files, and the list has holes | A patch to `controller.ts`, which holds players' saves, was not even marked high risk. `.cargo/config.toml` and `client/.npmrc` also passed | A list of what **is** allowed: code and styles in five folders of `client/src`. Everything else is refused. All of `client/src/game`, which holds the saves, is high risk |
| 2 | Some invisible or lookalike characters get through | Zero-width spaces are refused, but variation selectors, blank Hangul and Braille characters, and a Cyrillic "а" were accepted | Only plain keyboard characters pass. Curly quotes and long dashes are turned into plain ones first |
| 3 | A fooled model can quietly bury someone's request | A request marked "duplicate" closes and you hear nothing | A daily message listing everything closed without you, with the start of the player's words so you can judge |
| 4 | Fake player IDs get around the limit of 5 a day | 60 of 60 messages accepted | 50 messages a day are read, across all players. Up to 200 more wait for the next days, then new ones are refused. You get one alert when the limit is hit |

What these fixes cost:

- **A spec can't quote French or Arabic text.** A translation fix has to name the text by its key or in English.
- **The daily summary puts players' words in your Telegram chat.** Contact details the harness recognises are removed first, but the 90-day deletion doesn't reach Telegram. The privacy line in the game must say so.
- **A flood can still delay real players**, or get them refused while 200 messages wait. It can't cost much or go unnoticed.
- **The builder can't change the engine, server or bot.** Such a request says so in its risk line, and you build it yourself.

Still to do in phase 4b, because they need a real patch: refuse links to other files (symlinks), check both names of a renamed file, and treat new uses of the browser's storage as high risk wherever they appear.

### Weaknesses in the design

| # | Weakness | Fix |
|---|---|---|
| 5 | One Telegram account, or the AWS account, could approve builds | D1 |
| 6 | You could bypass the `master` rules, so a stolen key could too | D3 |
| 7 | "Merged but switched off" was assumed, never tested | A gate compares the game with the flag off against `master`: same screenshots, same replays. This is strong evidence, not proof |

### Where I disagree with the review

- **"The requester's ID is exposed in the flags file."** It isn't. Only a hash is stored. The nearby risk is real, though: whoever knows a player's raw ID can read replies meant for that player, so the ID must be random and never appear in a log or link.
- **"Invisible characters are not handled."** Partly. The common ones are already refused. Weakness 2 lists the ones that are not.
- **"Fix direct pushes by removing your bypass."** Not enough alone. If the rules only ask for a pull request, the harness App that opens it could also merge it. The rule must say that only you can update `master`.

## 4. Architecture

### 4.1 Overview

```mermaid
flowchart TB
    subgraph game["Game's AWS account"]
      SITE["Game website"]
      FL["flags.json"]
    end
    subgraph aws["Harness's own AWS account"]
      API["API Gateway<br/>size and rate limits"] --> Q["Two queues:<br/>players, owner"]
      Q --> ORC["Orchestrator<br/>plain Lambda + timer"]
      ORC <--> DB[("DynamoDB<br/>requests, traces, spend")]
      ORC --> TR["Triage: Claude on Bedrock<br/>no tools"]
    end
    subgraph gh["GitHub, LaGrande repo"]
      SHOW["Show the exact spec"] --> WAIT{"You approve"}
      WAIT --> B["Sandbox: Claude writes code<br/>no GitHub or AWS access"]
      B -->|patch file| PUB["Publish: path guard,<br/>opens pull request"]
      PUB --> G["Gates and preview"]
      G --> MERGE{"You merge"}
    end
    SITE -->|feedback| API
    ORC -->|"start workflow with spec"| SHOW
    ORC -->|"notifies, with a link"| TG["Telegram, your phone"]
    TG -->|"reject or stop only"| ORC
    G -->|signed webhook| ORC
    MERGE -->|"goes live switched off"| SITE
    ORC -->|"may write this one file"| FL
    FL --> SITE
```

### 4.2 Orchestrator

`received → triaged → awaiting_spec_approval → building → gating → awaiting_release → merged_dark → canary → released → announced`

It can also end in `rejected`, `duplicate`, `needs_human`, `build_failed`, `expired`, `rolled_back` or `killed`.

- The states and allowed moves live in one plain Python module with no AWS code. The demo and the cloud run the same logic.
- Each event (feedback, webhook, Telegram button) runs one short Lambda. A timer wakes requests that got stuck or expired.
- Every move is a conditional write, so a repeated event changes nothing. This is what replaces durable functions, and Phase 1's crash tests already cover it.

### 4.3 Triage

- **Model:** gpt-oss-120b on Bedrock, an open model that costs about $0.50 per 1,000 messages. AWS refuses Claude Haiku 5.5 for this account. One setting swaps the model, so Claude can be measured on the same messages later.
- **Output:** category, language, duplicate, risk, whether it can sit behind a flag, and a spec with pass/fail criteria. Our code checks the shape and length.
- **The game's rules never change because a player asked.** Such a wish is closed as "nothing to build" and shows up in your daily summary. A rule that doesn't work as described is a bug, and still reaches you.
- **Content that could offend is high risk.** New faces, animals, clothing or symbols can carry a meaning nobody intended, so you decide. The prompt asks for this, and a word list in code checks it.
- **The model can raise the risk but never lower it.** Code raises it for rules, saves, the neural encoding and player data. After the build, the files really changed are checked again.

### 4.4 Approval (option B)

1. The orchestrator starts the workflow with the spec as its input. Inputs can't change after that.
2. A first job checks the spec's characters again and prints the full text, its hash and its risk on the run page.
3. The build job waits on the `build` environment. You are its only required reviewer, only `master` can use it, and administrators can't skip the rule.
4. You read the text and approve. The build job then receives that same input, so what you saw is what gets built.
5. No answer after 14 days: the orchestrator cancels the run.

The harness's GitHub App is not a reviewer, so it can't approve. Any token of *yours* with enough rights could, including one stored on your PC. Protect your GitHub account with a passkey and remove old tokens.

### 4.5 Builder sandbox

| Job | Has | Does not have | Network |
|---|---|---|---|
| **Prepare** | Code from `master` | Any secret | Open, to download packages |
| **Build** (runs Claude) | Approved spec, code, Claude token | GitHub write, AWS | **Claude API only** |
| **Publish** (runs no changed code) | GitHub App token | Claude token | Open |
| **Gates** (runs the changed code) | The code | Any secret | Open |
| **Preview** (copies finished files) | Narrow AWS role for the dev site | Production | Open |

The build container:

- runs as a normal user, with no extra system rights, a read-only system, and memory and process limits;
- sees only a copy of the game's code. It doesn't see the runner's files or Docker's control socket;
- sits on a network with no way out except a small proxy, which allows the Claude API and nothing else;
- has Claude's web search and web fetch tools turned off. Web search runs on Anthropic's side, so our network limit would not stop it;
- can try up to 3 times within one approval, then stops. The number is fixed in the workflow, and the orchestrator allows one approved run per request.

**The token is the hard part.** The safest pattern keeps it outside the container, with the proxy adding it to each request. Anthropic documents that pattern for API keys. I found nothing confirming it for a subscription token, so:

- **Baseline:** the token is inside the container, the network allows only the Claude API, and the publish job refuses any patch that contains it.
- **Experiment in 4b:** try adding the token at the proxy. If it only works properly with an API key, you choose between that extra cost and the baseline.

### 4.6 Path guard and gates

The publish job's workflow comes from `master`, so a pull request can't weaken it. The guard has a short allowlist: code and styles in `client/src/ui`, `table`, `audio`, `i18n` and `game`. Everything else is refused: workflows, tests, build scripts, dependencies, infrastructure, `CLAUDE.md`, and test blocks inside source files. Files can be added to the list by you, never by the harness.

| Gate | Status |
|---|---|
| Rust tests, client build, Lambda build | Exist |
| Bot simulations | The simulator exists. A CI threshold must be added |
| Golden replays: recorded matches must give identical events and totals | New |
| Encoding check: may the neural bot need retraining? | New |
| Screenshots, before and after | Script exists, must run in CI |
| Flag-off comparison with `master` | New |

**Why golden replays matter.** When a stored match no longer fits the rules, the offline game deletes the player's save, and the online server crashes on that room. If old moves stay legal but score differently, totals change silently.

**What gates can't promise.** They run the changed code, and code written to cheat could fake a pass. They catch mistakes. Your own look at the diff catches intent.

### 4.7 Merge rules for `master`

Two rule sets, because a bypass skips every rule in its set:

1. **Only you may update `master`**, and only through a pull request.
2. **Checks must pass**, with no bypass for anyone.

I need to confirm on a test repository that the first also stops an App from merging. Someone with your GitHub login could still switch the rules off. These rules protect against leaked keys and mistakes, not a stolen login.

### 4.8 Preview, flags and rollback

- **Preview:** a new role that can write to the dev site and nothing else. Your existing deploy role never gets near a pull request. One preview at a time.
- **Flags:** `flags.json` sits on the game's site. The harness can write that single file across accounts. If it is missing or broken, every flag is off.
- **Rollout:** requester first, then everyone after 24 hours without errors.
- **Rollback:** any new kind of crash, or a failed test game, writes one file and turns the flag off. No build or deploy. With so few players, simple rules are more honest than statistics.

### 4.9 Identities

| Identity | Can do | Can't do | Kept in |
|---|---|---|---|
| GitHub App "dispatcher" | Start and cancel workflows | Push, approve, merge | Harness AWS account |
| GitHub App "publisher" | Push branches, open pull requests | Update `master`, change workflows | GitHub, `master` only |
| Claude token | Run the builder | Touch GitHub or AWS | GitHub, locked until you approve |
| Telegram bot | Message you, pass on "stop" | Start a build | Harness AWS account |
| Harness AWS role | Write `flags.json` | Anything else in the game's account | Harness AWS account |

### 4.10 Safety rules and what enforces them

| Rule | Enforced by |
|---|---|
| Feedback is untrusted | Triage has no tools, and its role can only call one model |
| Builder starts only by dispatch | The workflow has no other trigger |
| Only you approve | GitHub's required reviewer |
| Builder can't merge or deploy | It holds no credential for either, plus the rules on `master` |
| Max 3 attempts | A fixed limit in the workflow and one approved run per request |
| Monthly cap | Money is reserved before each paid call. No budget, no call |
| Kill switch | Checked before every step. Cancels runs and turns flags off |
| Never build or send twice | One key per step, looked up before any retry |
| No personal data | Redacted at intake, never logged, raw text deleted after 90 days |

One honest limit: if the connection drops at the wrong moment, Telegram may show you a message twice. The second copy does nothing.

## 5. Repo layout

```
lagrande-harness/
  README.md               diagram, 60-second demo, measured numbers
  docs/                   PLAN, ARCHITECTURE, later ATTACKS and RUNBOOK
  harness/
    core/                 states, risk, spec checks, rollout (no network, clock or database)
    ports.py              what the harness needs from outside
    orchestrator.py       moves a request one safe step at a time
    adapters/             local/ (exists), then aws/, github/, telegram/
    trace/                one page per request with every step
  sandbox/                builder container, proxy, and the escape tests
  evals/                  labelled messages, attacks, runner, saved reports
  infra/                  AWS CDK (Python)
  tests/
```

## 6. Changes to LaGrande

Each is its own pull request, opened only after your go-ahead.

| # | Pull request | Phase |
|---|---|---|
| 1 | Random player ID and feedback box in six languages, with a short privacy line | 3 |
| 2 | Golden replays and the encoding check | 4a |
| 3 | Flag reader (default off) and error reporting | 4a |
| 4 | Builder, publish and preview workflows, `CLAUDE.md`, preview role | 4b |

Settings on GitHub (rules, environments, Apps) are changed only with you, step by step.

## 7. Phases

Each ends with a demo command, passing tests and a short summary, then stops for you.

| Phase | Deliverable | Done when | What it teaches |
|---|---|---|---|
| 1 ✓ | Whole loop locally with simulated services | Done | State machines, idempotency, crash recovery |
| 1b ✓ | Fix weaknesses 1 to 4 | Done: every attack in section 3 is a test. All 83 tests pass on Python 3.15 | Allowlist against denylist |
| 2 ✓ | Real triage and evals | Done: 72 labelled messages in EN, FR, AR, 24 of them attacks, measured on real models | Prompt injection, honest measurement |
| 3 (live, first real message still to come) | AWS, Telegram and the **feedback box** | A real message from the live game reaches your phone | Serverless, webhooks, least privilege |
| 4a | Safety net in the game | Flags, replays, error reporting and `master` rules are live | Feature flags, regression tests |
| 4b | Sandbox, builder and gates | One small real request becomes a green pull request, and the **escape tests** pass | Isolation, network limits, secrets |
| 5 | Release notes and the demo video | One real request released, and filmed end to end | Telling the story |
| 6 | Rollback | A deliberately broken change is rolled back in a rehearsal | Operating a system |

The feedback box moves up to phase 3, so real messages collect while the rest is built.

**Escape tests: the piece to show employers.** A hostile script plays a fooled builder inside the real sandbox. It tries to reach an outside website, read files outside its folder, find secrets, write to system folders and start too many processes. The demo runs it twice, without the sandbox and with it, and prints what got through. The "without" run uses fake secrets.

**Evals.** With 50 messages, one mistake moves the score by 2 points, so reports show counts ("46 of 50") beside percentages. I drafted the labels, and you checked all 72 and changed 8, so they measure your judgement. Half of the messages are for improving the prompt. The other half is kept for the final measurement, and is run only once the prompt is settled.

## 8. Risks

| Risk | Effect | Answer |
|---|---|---|
| **A bad request that reads like a good one** | You approve something harmful | The biggest remaining risk. Full text shown, small allowlist, your look at the diff, flags |
| You approve on autopilot | The main control disappears | Risk shown first, few requests per day |
| Your GitHub login is stolen | Everything falls | Passkey on GitHub, old tokens removed. No design here survives this one |
| Claude token leaks | Someone uses your subscription | Locked until approval, one network destination, patch scan, revocation steps written down |
| Floods of fake feedback | Real messages wait, small spend | Daily and monthly caps. A flood can still delay real players |
| Rule change breaks stored matches | Lost saves, crashes | Golden replays, always high risk |
| A tested sandbox still has a hole | Builder escapes to the runner | The runner is a throwaway machine with no other secrets |
| Few real players | Thin numbers | Report real and test requests separately |
| This folder is inside OneDrive | Conflicts with Git | Consider moving the repo |

## 9. Cost

These are **estimates**, not measurements.

| Item | Estimate |
|---|---|
| Triage with gpt-oss-120b, measured on 72 messages | About $0.50 per 1,000 messages |
| API Gateway, queue, Lambda, DynamoDB at very low volume | Cents a month |
| GitHub Actions on a public repo, standard runners | $0 |
| A flood at the address's limit, all month | About $8, over the target. An email warns you within about an hour |
| Telegram | No charge that I know of |
| Builder | $0 extra, uses your Claude subscription limits |

Well under your $5 target. The cap in code stays at **$3**, with an AWS alarm at **$5**. AWS's alarm only sends an email, so the cap in code is the real stop. A separate account also makes the alarm count only the harness.

## 10. Open questions

1. Is `LaGrande-dev` deployed now? The preview needs it.
2. Answered: you checked the labels.
3. Which licence for the harness? I suggest MIT, so employers can run it.
4. Do you expect players under 16, or in the EU? I plan a short notice, 90-day deletion and a "forget me" button either way.
5. Answered: you keep the harness in Git yourself.

For D2, create a **standalone** account, not one inside AWS Organizations. The game's deploy guide warns that Organizations would end the game account's free credits.

**Not verified yet:** the approval page on a phone, whether the `master` rule stops App merges, the subscription token through a proxy, and Python 3.14 (I only have 3.15). Each gets checked before the phase that needs it.

## 11. Differences from the brief

| Brief | Plan | Why |
|---|---|---|
| Telegram and WhatsApp | Telegram | Your decision |
| Approve in the chat | Approve in GitHub, notified by chat | D1 |
| Durable functions, percentage canary, video per release | Cut | D5 to D7 |
| Claude Code GitHub Action | Claude Code command line in our container | D4 |
| Flag for the requester on dev | On production, after a switched-off merge | Dev and production don't share browser storage, so player IDs differ |
| Release notes with the feature | A second small pull request afterwards | Everyone sees the notes, so they must wait until everyone has the feature |
| Reply to the player | Shown in the game on their next visit | There are no accounts or addresses |
| No injection reaches the builder | "N of N known attacks stopped", with the list published | Nobody can prove "never" |
| `make demo` | `python -m harness demo`, with `make` as a shortcut | `make` isn't on your PC |

The subscription login is documented for CI and lasts a year. Anthropic describes it as meant for ordinary use of Claude Code. You approve each build of your own project, which I believe fits, but that is my reading, not a ruling. Anyone else running this project needs their own credential.

## 12. Sources

Read on 24 and 25 December 2026.

- Isolation: [secure deployment of agents](https://code.claude.com/docs/en/agent-sdk/secure-deployment), [choosing a sandbox](https://code.claude.com/docs/en/sandbox-environments), [Bash sandboxing](https://code.claude.com/docs/en/sandboxing), [dev containers](https://code.claude.com/docs/en/devcontainer), [network configuration](https://code.claude.com/docs/en/network-config)
- Claude Code: [authentication](https://code.claude.com/docs/en/authentication), [legal](https://code.claude.com/docs/en/legal-and-compliance), [GitHub Actions](https://code.claude.com/docs/en/github-actions)
- GitHub: [environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments), [reviewing deployments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments), [approval API](https://docs.github.com/en/rest/actions/workflow-runs), [available rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets), [creating rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository), [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
- AWS: [durable function limits](https://docs.aws.amazon.com/lambda/latest/dg/durable-invoking-esm.html), [Claude Haiku 5.5 on Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html), [structured outputs](https://docs.aws.amazon.com/bedrock/latest/userguide/structured-output.html)
- Prices and messaging: [Anthropic list price](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [Telegram Bot API](https://core.telegram.org/bots/api)
