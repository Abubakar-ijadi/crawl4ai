"""Crawl every URL in urls.txt with crawl4ai and save each page as Markdown.

Run locally:
    python automation/scheduled_crawl/crawl.py
Options:
    --urls FILE      URL list (default: urls.txt next to this script)
    --out DIR        output directory (default: crawl-output/ at repo root)
    --concurrency N  pages crawled at once (default: 5)

The GitHub Actions workflow .github/workflows/scheduled-crawl.yml runs this on a
schedule and commits whatever changed under the output directory.
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from crawl4ai import (
    AsyncWebCrawler,
    BrowserConfig,
    CacheMode,
    CrawlerRunConfig,
    DefaultMarkdownGenerator,
)

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent


def read_urls(path: Path) -> list[str]:
    urls = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            urls.append(line)
    return list(dict.fromkeys(urls))  # de-duplicate, keep order


def output_path(out_dir: Path, url: str) -> Path:
    """https://site.com/docs/page?x=1 -> out_dir/site.com/docs/page_x=1.md"""
    parsed = urlparse(url)
    path = parsed.path.strip("/") or "index"
    if parsed.query:
        path += "_" + parsed.query
    path = re.sub(r"[^A-Za-z0-9._/=-]+", "_", path)
    host = parsed.netloc.replace(":", "_")  # ':' is not allowed in Windows paths
    return out_dir / host / f"{path}.md"


async def crawl(urls: list[str], out_dir: Path, concurrency: int) -> int:
    browser_config = BrowserConfig(headless=True, verbose=False)
    run_config = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        markdown_generator=DefaultMarkdownGenerator(),
        semaphore_count=concurrency,
        page_timeout=60_000,
    )

    summary = []
    async with AsyncWebCrawler(config=browser_config) as crawler:
        results = await crawler.arun_many(urls=urls, config=run_config)

    for result in results:
        entry = {"url": result.url, "success": result.success}
        if result.success:
            target = output_path(out_dir, result.url)
            target.parent.mkdir(parents=True, exist_ok=True)
            # No timestamp inside the page file: the file only changes (and gets
            # committed) when the page content itself changes.
            target.write_text(result.markdown.raw_markdown.strip() + "\n")
            entry["file"] = str(target.relative_to(out_dir))
            print(f"OK    {result.url} -> {target}")
        else:
            # crawl4ai errors can include a long code excerpt; keep the gist.
            entry["error"] = (result.error_message or "unknown error").strip()[:500]
            print(f"FAIL  {result.url}: {entry['error']}", file=sys.stderr)
        summary.append(entry)

    failures = sum(not e["success"] for e in summary)
    (out_dir / "_last_run.json").write_text(
        json.dumps(
            {
                "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "succeeded": len(summary) - failures,
                "failed": failures,
                "pages": summary,
            },
            indent=2,
        )
        + "\n"
    )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--urls", type=Path, default=HERE / "urls.txt")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "crawl-output")
    parser.add_argument("--concurrency", type=int, default=5)
    args = parser.parse_args()

    urls = read_urls(args.urls)
    if not urls:
        sys.exit(f"No URLs found in {args.urls}")
    args.out.mkdir(parents=True, exist_ok=True)

    failures = asyncio.run(crawl(urls, args.out, args.concurrency))
    print(f"\nDone: {len(urls) - failures} ok, {failures} failed")
    # Fail the run only if every page failed; partial results still get committed.
    sys.exit(1 if failures == len(urls) else 0)


if __name__ == "__main__":
    main()
