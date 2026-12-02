# Scheduled crawl → commit

A GitHub Actions automation that crawls a list of pages with crawl4ai on a
schedule and commits each page's Markdown to `crawl-output/`. Because a page
file only changes when the page's content changes, git history becomes a
change log for every page you track.

| File | Purpose |
|---|---|
| `automation/scheduled_crawl/urls.txt` | The pages to crawl, one URL per line |
| `automation/scheduled_crawl/crawl.py` | Crawls the URLs and writes Markdown |
| `.github/workflows/scheduled-crawl.yml` | Runs it on a schedule and commits changes |
| `crawl-output/<host>/<path>.md` | One Markdown file per page |
| `crawl-output/_last_run.json` | Status of the latest run (successes, errors) |

## Setup

1. Put your URLs in `urls.txt`.
2. Change the `cron:` line in the workflow if daily at 06:17 UTC doesn't suit.
3. Merge to the default branch. GitHub only runs scheduled workflows from the
   default branch, and on a fork you must first enable workflows in the
   **Actions** tab.
4. Run it once by hand: **Actions → Scheduled crawl → Run workflow**.

## Using the results

```bash
git log -p -- crawl-output/          # every change to every page
git log -p -- crawl-output/example.com/index.md   # one page
```

## Running locally

```bash
pip install -e .
python -m playwright install chromium
python automation/scheduled_crawl/crawl.py
```

Options: `--urls FILE`, `--out DIR`, `--concurrency N`.

A run exits non-zero only if every page fails; partial results are still saved
and committed. Note that crawl4ai treats near-empty pages as blocked by
anti-bot protection, so very small pages may be reported as failures.
