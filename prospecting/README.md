# Weekly insurance-agent prospecting (Ijadi)

Every Sunday evening (America/New_York), a **Claude scheduled task (routine)**
runs this pipeline. It finds up to 50 new US insurance agencies whose public
reviews show call or follow-up problems and verifies a public business email
for each one. It then drafts a personalised email for each and posts the
results to #email-marketing-prospecting and your DM through the Slack
connector. **It never sends email to prospects.** Outreach waits for your
approval.

- What the routine does each week: [`ROUTINE.md`](ROUTINE.md)
- Settings (Slack targets, sender, mailing address, time budget): [`routine.env`](routine.env)

## How a run works

| Step | Module | What happens |
|---|---|---|
| 1 Source | `search.py` | Runs about 400 complaint-phrase queries, each naming a state, through the free `ddgs` (DuckDuckGo) library, or a self-hosted SearXNG if `SEARXNG_URL` is set. Keeps BBB, Trustpilot and carrier agent-locator pages (Allstate, Farmers, State Farm, Nationwide, American Family). |
| 1–2 Read reviews | `crawl.py`, `reviews.py` | Fetches pages with crawl4ai `arun_many`. Respects robots.txt, sends at most 1 request per domain every 2–3 s, retries with backoff and caches pages for the run. Reads reviews from JSON-LD, embedded JSON, `JsonCssExtractionStrategy` schemas and a DOM fallback. |
| 2 Qualify | `pipeline.py` | Keeps an agency only if it has 2+ dated call/communication complaints from the last 18 months (reviews rated 4–5 stars are ignored). Drops carrier head offices, closed businesses and anything in `prospects/history.csv`. |
| 3 Research | `agency.py` | Crawls the agency site and its contact/about/team pages. Collects the agent's name, carrier or Independent, lines of business and team size. |
| 4 Email | `emails.py` | Uses only addresses printed on a page (mailto, text, `[at]` obfuscation, Cloudflare-protected). Each address needs a source URL, an email-validator syntax check and an MX record. Prefers personal over generic addresses. Free-mail addresses are skipped. |
| 5 Write | `compose.py` | Writes an 80–120 word email from the agency's own facts. Varies the wording so no two emails read alike. The CAN-SPAM footer uses `COMPANY_ADDRESS`. |
| 6 QA | `qa.py` | Checks every row, duplicates, the 5-per-state cap and the state spread. Re-crawls 10 random rows; rows that fail are replaced from the reserve. |
| 7 Deliver | `deliver.py`, `ROUTINE.md` | Writes a Slack canvas (one section per prospect with the evidence, subject and full email), the Slack summary and the CSV (`prospects/runs/`). The routine posts them to the channel and your DM, adds the message links, then records the week in `history.csv` and commits it. |

A Pain Score (1–10) is built from four parts. Frequency is worth up to 3 points, recency up to 2.5, severity (switched or cancelled) up to 2.5 and rating impact up to 2.

## One-time setup

1. **Network access:** set the cloud environment's network access to **Full**.
   The pipeline must reach review sites, every agency's own website and
   DNS-over-HTTPS for MX checks, so a list of allowed domains is not enough.
2. **Slack connector:** connected in claude.ai and attached to the scheduled
   task. Posts appear as your Slack user.
3. **Mailing address:** put it in `COMPANY_ADDRESS` in `routine.env` before
   sending any of the emails.

Optional: `PROSPECT_DELIVERY=api` switches to posting with a Slack bot token
and creating a Google Sheet with a service account. Those variables are listed
in `config.py`.

## Running it

- **Now:** ask Claude to fire the scheduled task, or run the steps in `ROUTINE.md` yourself.
- **Dry run:**
  ```bash
  PROSPECT_DELIVERY=none python -m prospecting.pipeline
  ```
  This writes files to `prospects/output/` and leaves history untouched.
- **Tests (offline):**
  ```bash
  python -m pytest prospecting/tests -q
  ```

## Limits to expect

- **Google Maps, Yelp, Facebook and Nextdoor are not crawled.** Their terms or robots.txt forbid it, or reviews sit behind a login. Every summary lists them as blocked.
- **The weekly yield may fall short of 50.** An agency needs dated complaints on a page we may crawl *and* a public, non-free-mail email with an MX record. State Farm agent pages rarely print an email. When the run comes up short, the summary gives the reason and the funnel counts. It never pads the list.
- Search engines can rate-limit the free search. The summary reports search errors.
- If a site changes its markup, the JSON-LD and DOM fallbacks usually still find its reviews. Check the "Funnel" line in the summary to spot a drop in yield.
