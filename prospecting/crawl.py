"""Polite page fetching with crawl4ai.

Every page the pipeline reads (review pages, agency sites, contact pages,
carrier agent pages, spot-checks) goes through :class:`Fetcher`, which wraps
``AsyncWebCrawler.arun_many`` and adds:

* robots.txt enforcement (crawl4ai ``check_robots_txt=True``)
* at most one request per domain every 2-3 seconds: URLs are sent in rounds
  that hold at most one URL per domain, with a 2-3 s pause between rounds
* retry with exponential backoff for timeouts / 429 / 5xx
* an in-run cache so a page is fetched once per run
* a per-domain log of what was blocked, for the Slack summary
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Optional
from urllib.parse import urldefrag, urlparse

from .config import PER_DOMAIN_DELAY, USER_AGENT

log = logging.getLogger(__name__)

BLOCK_MARKERS = (
    "access denied",
    "verify you are human",
    "are you a robot",
    "complete the security check",
    "unusual traffic",
    "request blocked",
    "attention required! | cloudflare",
    "pardon our interruption",
)


@dataclass
class Page:
    url: str
    ok: bool
    status: Optional[int] = None
    final_url: str = ""
    html: str = ""
    markdown: str = ""
    internal_links: list[dict] = field(default_factory=list)
    external_links: list[dict] = field(default_factory=list)
    error: str = ""
    blocked: str = ""  # "robots" | "bot-wall" | "http-403" | ...

    @property
    def domain(self) -> str:
        return host_of(self.final_url or self.url)


def host_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def canonical(url: str) -> str:
    url, _ = urldefrag(url.strip())
    return url


class Fetcher:
    """Async context manager around one shared crawl4ai browser."""

    def __init__(
        self,
        per_domain_delay: tuple[float, float] = PER_DOMAIN_DELAY,
        max_retries: int = 2,
        page_timeout_ms: int = 45_000,
        concurrency: int = 6,
    ):
        self.per_domain_delay = per_domain_delay
        self.max_retries = max_retries
        self.page_timeout_ms = page_timeout_ms
        self.concurrency = concurrency
        self.cache: dict[str, Page] = {}
        self.blocked: dict[str, set[str]] = defaultdict(set)  # domain -> reasons
        self.fetch_count = 0
        self._host_next: dict[str, float] = {}  # host -> earliest next request time
        self._lock = asyncio.Lock()
        self._crawler = None
        self._run_config = None
        self._dispatcher = None

    async def __aenter__(self) -> "Fetcher":
        from crawl4ai import (
            AsyncWebCrawler,
            BrowserConfig,
            CacheMode,
            CrawlerRunConfig,
            RateLimiter,
            SemaphoreDispatcher,
        )

        # In a Claude cloud session all egress goes through the session proxy;
        # Chromium does not pick HTTPS_PROXY up by itself.
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        browser_cfg = BrowserConfig(
            headless=True,
            user_agent=USER_AGENT,
            verbose=False,
            text_mode=True,  # skip images: faster and lighter on the sites
            proxy_config={"server": proxy} if proxy else None,
        )
        self._run_config = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS,  # we cache in memory for the run
            check_robots_txt=True,
            user_agent=USER_AGENT,
            wait_until="domcontentloaded",
            page_timeout=self.page_timeout_ms,
            delay_before_return_html=1.5,
            remove_overlay_elements=True,
            verbose=False,
            stream=False,
        )
        # RateLimiter adds crawl4ai's own backoff on 429/503 responses.
        self._dispatcher = SemaphoreDispatcher(
            semaphore_count=self.concurrency,
            rate_limiter=RateLimiter(
                base_delay=self.per_domain_delay, max_delay=60.0, max_retries=3
            ),
        )
        self._crawler = AsyncWebCrawler(config=browser_cfg)
        await self._crawler.start()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._crawler is not None:
            await self._crawler.close()

    # ------------------------------------------------------------------
    async def fetch(self, url: str, fresh: bool = False) -> Page:
        return (await self.fetch_many([url], fresh=fresh))[canonical(url)]

    async def fetch_many(self, urls: Iterable[str], fresh: bool = False) -> dict[str, Page]:
        """Fetch URLs politely. ``fresh=True`` ignores the in-run cache
        (used by the spot-check, which must re-crawl)."""
        urls = list(urls)
        wanted = []
        for u in urls:
            if not u or not u.startswith(("http://", "https://")):
                continue
            c = canonical(u)
            if (fresh or c not in self.cache) and c not in wanted:
                wanted.append(c)
        # One fetch_many at a time, so per-host spacing holds across callers.
        async with self._lock:
            await self._fetch_wanted(wanted)
        return {
            canonical(u): self.cache.get(canonical(u)) or Page(url=u, ok=False, error="invalid url")
            for u in urls
            if u
        }

    async def _fetch_wanted(self, wanted: list[str]) -> None:
        attempt = 0
        pending = wanted
        while pending and attempt <= self.max_retries:
            if attempt:
                backoff = (2**attempt) * random.uniform(*self.per_domain_delay)
                log.info("retrying %d urls after %.1fs", len(pending), backoff)
                await asyncio.sleep(backoff)
            retry: list[str] = []
            for batch in _rounds(pending):
                await self._wait_for_hosts(batch)
                pages = await self._crawl_round(batch)
                done = time.monotonic()
                for u in batch:
                    self._host_next[host_of(u)] = done + random.uniform(*self.per_domain_delay)
                for p in pages:
                    if _retryable(p) and attempt < self.max_retries:
                        retry.append(p.url)
                    else:
                        self.cache[p.url] = p
            pending = retry
            attempt += 1

    async def _wait_for_hosts(self, batch: list[str]) -> None:
        now = time.monotonic()
        wait = max((self._host_next.get(host_of(u), 0.0) - now for u in batch), default=0.0)
        if wait > 0:
            await asyncio.sleep(wait)

    async def _crawl_round(self, batch: list[str]) -> list[Page]:
        self.fetch_count += len(batch)
        try:
            results = await self._crawler.arun_many(
                urls=batch, config=self._run_config, dispatcher=self._dispatcher
            )
        except Exception as exc:  # browser crash etc.: report every URL as failed
            log.warning("arun_many failed: %s", exc)
            return [Page(url=u, ok=False, error=f"crawler error: {exc}") for u in batch]

        by_url = {}
        for r in results:
            by_url[canonical(r.url)] = r
        pages = []
        for u in batch:
            r = by_url.get(u)
            pages.append(self._to_page(u, r))
        return pages

    def _to_page(self, url: str, r) -> Page:
        if r is None:
            return Page(url=url, ok=False, error="no result")
        status = getattr(r, "status_code", None)
        err = r.error_message or ""
        html = r.html or ""
        md = ""
        try:
            md = str(r.markdown.raw_markdown if hasattr(r.markdown, "raw_markdown") else r.markdown or "")
        except Exception:
            md = ""
        page = Page(
            url=url,
            ok=bool(r.success) and bool(html),
            status=status,
            final_url=getattr(r, "redirected_url", None) or url,
            html=html,
            markdown=md,
            internal_links=(r.links or {}).get("internal", []) if r.links else [],
            external_links=(r.links or {}).get("external", []) if r.links else [],
            error=err,
        )
        domain = page.domain
        if "robots.txt" in err.lower():
            page.ok = False
            page.blocked = "robots"
        elif status in (401, 403, 429):
            page.ok = False
            page.blocked = f"http-{status}"
        elif status is not None and status >= 400:
            page.ok = False
        elif page.ok and _looks_like_bot_wall(html):
            page.ok = False
            page.blocked = "bot-wall"
        if page.blocked:
            self.blocked[domain].add(page.blocked)
        return page


def _rounds(urls: list[str]) -> list[list[str]]:
    """Split URLs into rounds holding at most one URL per domain."""
    queues: dict[str, list[str]] = defaultdict(list)
    for u in urls:
        queues[host_of(u)].append(u)
    rounds: list[list[str]] = []
    while any(queues.values()):
        rnd = [q.pop(0) for q in queues.values() if q]
        rounds.append(rnd)
    return rounds


def _retryable(p: Page) -> bool:
    if p.ok or p.blocked == "robots":
        return False
    if p.status in (404, 410, 401, 403):
        return False
    if p.status == 429 or (p.status or 0) >= 500:
        return True
    e = p.error.lower()
    return any(k in e for k in ("timeout", "net::", "connection", "crawler error", "no result"))


def _looks_like_bot_wall(html: str) -> bool:
    if len(html) > 60_000:
        return False  # real pages are big; walls are small
    head = html[:20_000].lower()
    return any(m in head for m in BLOCK_MARKERS)
