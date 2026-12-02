# Weekly prospecting routine: runbook

A Claude scheduled task follows this file every Sunday evening (America/New_York).
It runs the pipeline, posts the results to Slack through the Slack connector,
and records what was delivered. **Research and drafting only: never email,
call or message any insurance agent.** Outreach waits for the owner's approval.

Settings live in `prospecting/routine.env`. Change behaviour there or in this
file, not in the scheduled task's prompt.

## 1. Get the code

1. The repository is `Abubakar-ijadi/crawl4ai`, branch `claude/wonderful-bohr-0gncmj`
   (or `PROSPECT_GIT_BRANCH` in `routine.env`). If it is not in the container,
   attach it with `add_repo` (access `push`), clone it, and check out that branch.
   Then `git pull`.
2. Install everything (from the repository root):
   ```bash
   pip install -q -e . -r prospecting/requirements.txt
   ```
   Then match the Python Playwright to the browser already installed in the
   container. Do not run `playwright install` when the version check works:
   ```bash
   pip install -q "playwright==$(node -p "require('playwright/package.json').version")"
   ```
   Run `python -m playwright install --with-deps chromium` only if `node` is missing.

## 2. Check the network

```bash
curl -sS -o /dev/null -w '%{http_code}' --max-time 20 https://www.bbb.org/robots.txt
```
If this does not print `200`, the environment's network access is too narrow
(the pipeline must reach review sites, agency websites and DNS-over-HTTPS).
Post the alert in step 5 with the reason
"network access is not Full: www.bbb.org is unreachable" and stop.

## 3. Run the pipeline

The run takes up to about 3 hours, longer than one foreground command may run,
so start it detached and wait for it:
```bash
mkdir -p prospects/output
set -a; . prospecting/routine.env; set +a
export PROSPECT_RUN_DATE=$(TZ=America/New_York date +%F) CRAWL4AI_NO_CLOUD_NOTICE=1
setsid nohup python -m prospecting.pipeline > prospects/output/run.log 2>&1 &
echo $! > prospects/output/run.pid
```
Wait until the process exits (`kill -0 $(cat prospects/output/run.pid)` fails).
Check about every 5 minutes, and do not end the session while it runs.
Afterwards read the last 40 lines of `prospects/output/run.log`.

If `prospects/output/failure.txt` exists, or there is no
`prospects/output/slack-summary-$PROSPECT_RUN_DATE.md`, the run failed: post
the alert (step 5) with the first line of `failure.txt` or of the log's
error, and stop.

## 4. Deliver to Slack (connector tools, not the API)

Let `D=$PROSPECT_RUN_DATE`. Files are in `prospects/output/`.

1. **Canvas:** create a Slack canvas titled
   `Insurance Agent Prospects — Missed Calls — D`. Its content is
   `canvas-D.md`, unchanged. If the tool rejects it as too large, split it at a
   `---` line into two canvases, "(1 of 2)" and "(2 of 2)". Keep the canvas link(s).
2. Replace the text `CANVAS_URL` in `slack-summary-D.md` with the canvas
   link(s). The file must then contain no `CANVAS_URL`.
3. **Channel post:** send `slack-summary-D.md` to `SLACK_CHANNEL_ID` exactly as
   written. If it is longer than 4,800 characters, split it at a blank line
   into two messages; the second goes as a thread reply. Keep the message link.
4. **DM:** send the same text to `SLACK_USER_ID`. Keep the message link.
5. **Delivery confirmation:** reply in the thread of each of the two posts:
   `Delivery confirmed. Channel post: <link> · DM: <link>`.

Do not edit, add to or "improve" the summary, canvas or email text. If something
looks wrong, deliver it anyway and add one line about it in the confirmation reply.

## 5. Alerts (failures and early stops)

Send this to `SLACK_CHANNEL_ID` and `SLACK_USER_ID`:
`:x: Insurance prospecting run did not complete (D). Reason: <reason>. No prospects were delivered this week.`
A run that delivers fewer than 50 is **not** a failure. Its summary already
states the shortfall and why, so post it as normal.

## 6. Record and commit (only after step 4 succeeded)

Run this only if at least one of the two Slack posts went through:
```bash
python -m prospecting.pipeline record-history
git add prospects/history.csv prospects/runs/
git commit -m "prospects: add $PROSPECT_RUN_DATE prospects to history"
git push -u origin "$PROSPECT_GIT_BRANCH"
```
If the push is rejected, run `git pull --rebase origin "$PROSPECT_GIT_BRANCH"`
and push again, up to 4 times. Never force-push. If delivery failed, do not
record history: next week can then use those agencies again.

## 7. Finish

End with a short note covering the delivered count, the canvas link and the two
message links. List anything that went wrong.
