# Putting the harness on AWS

Steps 1 to 5 were done on 30 December 2026, and test messages went from the
public address to the owner's phone. The game has its suggestion box (step 6)
since version 0.19.0.

## What gets created

| Part | What it does | What it may do |
|---|---|---|
| **Door** (Lambda behind API Gateway) | The only public part. Checks each message and puts it in a queue | Add to two queues, read two settings. No database, no model, no Telegram |
| **Two queues** | One for players, one for you, so a flood of feedback can't hold up `/stop` | |
| **Worker** (Lambda) | Takes messages from the queues, and wakes every 15 minutes | Use one table, call one model, read two settings |
| **Table** (DynamoDB) | Requests, traces, spending | No backups, because they would keep players' words after the promised 90 days |
| **Alarms** | Email you if a message fails five times, the worker keeps failing, or over 1,000 calls arrive in an hour | |
| **Budget** | Emails you at $2.50 and $5, and when AWS expects to pass $5 | Only sends email. It stops nothing |

All of it is described in `infra/stack.py`, and `tests/test_infra.py` checks who may do what.

**In phase 3 your phone has no Approve button.** There is no builder yet, so
requests are kept until there is one. You can reject a request, ask for
`/status`, or send `/stop`. Starting again after a stop needs your computer.

## What it can cost

With a few messages a day I expect cents a month. The AI has its own cap of $3
a month, in code.

The worst case is someone flooding the feedback address all month at its limit
of one message a second. From AWS's prices that is roughly $8: about $2.60 for
API Gateway, $2.80 for the queue, $1.30 for the database and $0.90 for Lambda.
That is over the $5 target. You would get an email within about an hour, and
could then remove the address. `/stop` stops the work, but not calls to the address.

## Steps

You do the steps that need your logins or secrets. Never paste the bot's token
into a chat.

**1. A second AWS project.** At settings.aws.com choose "Create project" and
name it
`LaGrandeHarness` (only letters, digits and periods are allowed). Your login stays the same. Then sign in to it under a
new name. The existing `lagrande-harness` profile points at the game's project.

```powershell
aws login --profile harness-cloud --region us-east-2
```

**2. The tools**, in this folder. They go outside it, because OneDrive would
otherwise copy thousands of small files:

```powershell
python -m venv "$HOME\.venvs\lagrande-harness"
```
```powershell
& "$HOME\.venvs\lagrande-harness\Scripts\Activate.ps1"
```
```powershell
pip install -e ".[aws,dev]"
```

**3. The Telegram bot.** In Telegram, open @BotFather, send `/newbot` and
follow it. Then run the next command. It asks for the token without showing it,
and gives you a number to send to your bot. That is how the harness learns
which account is yours.

```powershell
python -m harness.cloud --profile harness-cloud setup
```

**4. Create it.** The first command prepares the account once. The second lists
what it will create and asks before going on.

```powershell
cd infra; npx aws-cdk@2 bootstrap --profile harness-cloud -c alertEmail=YOUR_EMAIL
```
```powershell
npx aws-cdk@2 deploy --profile harness-cloud -c alertEmail=YOUR_EMAIL; cd ..
```

AWS then emails you a link to confirm the alarms.

**5. Connect Telegram.** Your phone should show "The harness is connected."

```powershell
python -m harness.cloud --profile harness-cloud connect
```

**6. The suggestion box in the game.** It needs the feedback address that step 5
prints, as `"feedbackUrl"` in the game's `infra/cdk.json`. Without that address
the game shows no box.

## Taking it down

`npx aws-cdk@2 destroy` in `infra` removes everything but the table, which is
protected so that it can't vanish by accident. Delete that in the AWS console,
and the three settings under `/lagrande-harness/` in Parameter Store.
