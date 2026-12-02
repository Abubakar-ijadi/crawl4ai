# Weekly insurance-agent prospecting (Ijadi)

Every Sunday at 10:00 PM Eastern, `.github/workflows/insurance-prospecting.yml`
finds up to 50 new US insurance agencies whose public reviews show call or
follow-up problems. It verifies a public business email for each one, writes a
personalised email for each, and delivers the list to Google Sheets and Slack.
**It never sends email to prospects.** Outreach waits for your approval.

## How a run works

| Step | Module | What happens |
|---|---|---|
| 1 Source | `search.py` | Runs about 400 complaint-phrase queries, each naming a state, through a SearXNG container started on the runner (falls back to `ddgs`). Keeps BBB, Trustpilot and carrier agent-locator pages (Allstate, Farmers, State Farm, Nationwide, American Family). |
| 1–2 Read reviews | `crawl.py`, `reviews.py` | Fetches pages with crawl4ai `arun_many`. Respects robots.txt, sends at most 1 request per domain every 2–3 s, retries with backoff and caches pages for the run. Reads reviews from JSON-LD, embedded JSON, `JsonCssExtractionStrategy` schemas and a DOM fallback. |
| 2 Qualify | `pipeline.py` | Keeps an agency only if it has 2+ dated call/communication complaints from the last 18 months (reviews rated 4–5 stars are ignored). Drops carrier head offices, closed businesses and anything in `prospects/history.csv`. |
| 3 Research | `agency.py` | Crawls the agency site and its contact/about/team pages. Collects the agent's name, carrier or Independent, lines of business and team size. |
| 4 Email | `emails.py` | Uses only addresses printed on a page (mailto, text, `[at]` obfuscation, Cloudflare-protected). Each address needs a source URL, an email-validator syntax check and an MX record. Prefers personal over generic addresses. Free-mail addresses are skipped. |
| 5 Write | `compose.py` | Writes an 80–120 word email from the agency's own facts. Varies the wording so no two emails read alike. The CAN-SPAM footer uses `COMPANY_ADDRESS`. |
| 6 QA | `qa.py` | Checks every row, duplicates, the 5-per-state cap and the state spread. Re-crawls 10 random rows; rows that fail are replaced from the reserve. |
| 7 Deliver | `deliver.py` | Writes the Google Sheet and CSV, posts to the channel and your DM (the CSV is attached to both), then appends the week's prospects to `history.csv`. The workflow commits that file. |

A Pain Score (1–10) is built from four parts. Frequency is worth up to 3 points, recency up to 2.5, severity (switched or cancelled) up to 2.5 and rating impact up to 2.

## One-time setup

1. **Merge to the default branch.** GitHub only runs scheduled workflows from the default branch.
2. **Secrets** (Settings → Secrets and variables → Actions → Secrets):
   - `SLACK_BOT_TOKEN`: the bot token needs the `chat:write` and `files:write` scopes. Invite the bot to #email-marketing-prospecting.
   - `SLACK_CHANNEL_ID`: the ID of #email-marketing-prospecting (starts with `C`).
   - `SLACK_USER_ID`: your member ID (starts with `U`), used for the DM.
   - `GOOGLE_SERVICE_ACCOUNT_JSON`: the full JSON key. Enable the Google Sheets and Google Drive APIs.
3. **Variables** (the same page, Variables tab):
   - `SENDER_NAME` and `SENDER_TITLE` (optional). If unset, the emails use "The Ijadi Team" and "Customer Success".
   - `COMPANY_ADDRESS`: required before any email is sent. Until it is set, every footer ends with `[MAILING ADDRESS REQUIRED BEFORE SENDING]` and the Slack summary opens with a warning.
   - `GOOGLE_DRIVE_FOLDER_ID`: **needed in practice.** Service accounts have no Drive storage of their own, so creating a sheet in the account's own Drive fails. Create a folder in a Shared Drive, add the service account's email as a Content manager, and put the folder's ID here.
   - `GOOGLE_SHARE_EMAILS`: optional, comma-separated. Each address gets edit access to every new sheet.

## Running it

- **Manually:** Actions → "Insurance prospecting (weekly)" → Run workflow. Tick *Dry run* to skip Sheets, Slack and the history update.
- **Locally:**
  ```bash
  pip install -e . -r prospecting/requirements.txt && python -m playwright install chromium
  ```
  ```bash
  PROSPECT_DRY_RUN=true python -m prospecting.pipeline
  ```
- **Tests (offline):**
  ```bash
  python -m pytest prospecting/tests -q
  ```

Output goes to `prospects/output/`, which is gitignored and uploaded as a workflow artifact for 90 days. It holds the CSV, the Slack summary (`summary-*.md`) and run stats (`run-*.json`).

## Limits to expect

- **Google Maps, Yelp, Facebook and Nextdoor are not crawled.** Their terms or robots.txt forbid it, or reviews sit behind a login. Every summary lists them as blocked.
- **The weekly yield may fall short of 50.** An agency needs dated complaints on a page we may crawl *and* a public, non-free-mail email with an MX record. State Farm agent pages rarely print an email. When the run comes up short, the summary gives the reason and the funnel counts. It never pads the list.
- Searches from shared GitHub runner IPs can be rate-limited. The summary reports search errors.
- If a site changes its markup, the JSON-LD and DOM fallbacks usually still find its reviews. Check the "Funnel" line in the summary to spot a drop in yield.
