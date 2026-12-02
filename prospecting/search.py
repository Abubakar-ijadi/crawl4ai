"""Candidate discovery through free search: SearXNG (self-hosted) or ddgs.

The workflow starts a throwaway SearXNG container on the runner and sets
SEARXNG_URL. When it is missing or failing, we fall back to the open-source
``ddgs`` (DuckDuckGo search) library. No paid search API is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from dataclasses import dataclass
from typing import Optional

from .config import SEARCH_DELAY, USER_AGENT

log = logging.getLogger(__name__)


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str
    query: str
    engine: str


# Complaint phrases (Step 1). Each is used inside quotes.
COMPLAINT_PHRASES = [
    "never called back",
    "never call back",
    "no one answers the phone",
    "nobody answers the phone",
    "never answer the phone",
    "left a voicemail",
    "left several messages",
    "voicemail is full",
    "never returned my call",
    "never returned my calls",
    "can't reach",
    "couldn't reach anyone",
    "hard to get ahold of",
    "impossible to reach",
    "on hold for",
    "no follow up",
    "never followed up",
    "never heard back",
    "won't return calls",
    "doesn't return calls",
]

INSURANCE_TERMS = [
    '"insurance agency"',
    '"insurance agent"',
    "insurance",
]

# (label, query prefix). Platforms that forbid crawling by robots.txt
# (Yelp, Google Maps, Facebook, Nextdoor) are not searched: we could not read
# their review pages anyway, and the summary reports them as blocked.
PLATFORM_SCOPES = [
    ("BBB", "site:bbb.org"),
    ("Trustpilot", "site:trustpilot.com"),
    ("Allstate agent page", "site:agents.allstate.com"),
    ("Farmers agent page", "site:agents.farmers.com"),
    ("State Farm agent page", "site:statefarm.com/agent"),
    ("Nationwide agent page", "site:agency.nationwide.com"),
    ("American Family agent page", "site:amfam.com"),
    ("open web", ""),
]

# Platforms we know we will not crawl, reported in every summary.
NOT_CRAWLED_PLATFORMS = {
    "Google Maps / Google Business reviews": "Google's terms and robots.txt forbid automated review collection",
    "Yelp": "robots.txt disallows general crawlers",
    "Facebook": "reviews sit behind a login wall",
    "Nextdoor": "reviews sit behind a login wall",
}

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}


def build_queries(seed: str, limit: int) -> list[tuple[str, str]]:
    """Return (platform_label, query) pairs, shuffled deterministically per week.

    Every query names a state so results spread across the country; states are
    interleaved so the first queries already cover many of them.
    """
    rng = random.Random(int(hashlib.sha256(seed.encode()).hexdigest(), 16))
    states = list(US_STATES.values())
    states.remove("District of Columbia")
    rng.shuffle(states)
    phrases = COMPLAINT_PHRASES[:]
    rng.shuffle(phrases)
    scopes = PLATFORM_SCOPES[:]

    out: list[tuple[str, str]] = []
    seen = set()
    i = 0
    while len(out) < limit and i < limit * 4:
        state = states[i % len(states)]
        phrase = phrases[(i // len(states) + i) % len(phrases)]
        label, scope = scopes[i % len(scopes)]
        term = INSURANCE_TERMS[(i // 7) % len(INSURANCE_TERMS)]
        q = " ".join(x for x in (scope, term, f'"{phrase}"', state) if x)
        if q not in seen:
            seen.add(q)
            out.append((label, q))
        i += 1
    return out


class Searcher:
    def __init__(self, searxng_url: str = ""):
        self.searxng_url = searxng_url.rstrip("/")
        self.queries_run = 0
        self.errors: dict[str, int] = {}
        self._searxng_failures = 0
        self._ddgs_failures = 0

    async def search(self, query: str, max_results: int = 20) -> list[SearchHit]:
        await asyncio.sleep(random.uniform(*SEARCH_DELAY))
        self.queries_run += 1
        hits: list[SearchHit] = []
        if self.searxng_url and self._searxng_failures < 15:
            hits = await self._searxng(query, max_results)
        if not hits and self._ddgs_failures < 25:
            hits = await asyncio.to_thread(self._ddgs, query, max_results)
        return hits

    async def _searxng(self, query: str, max_results: int) -> list[SearchHit]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
                r = await client.get(
                    f"{self.searxng_url}/search",
                    params={"q": query, "format": "json", "language": "en-US", "safesearch": 0},
                )
                r.raise_for_status()
                data = r.json()
        except Exception as exc:
            self._searxng_failures += 1
            self.errors["searxng"] = self.errors.get("searxng", 0) + 1
            log.debug("searxng failed for %r: %s", query, exc)
            return []
        out = []
        for item in data.get("results", [])[:max_results]:
            if item.get("url"):
                out.append(
                    SearchHit(
                        url=item["url"],
                        title=item.get("title", ""),
                        snippet=item.get("content", ""),
                        query=query,
                        engine="searxng",
                    )
                )
        if not out:
            self.errors["searxng-empty"] = self.errors.get("searxng-empty", 0) + 1
        return out

    def _ddgs(self, query: str, max_results: int) -> list[SearchHit]:
        try:
            from ddgs import DDGS
        except ImportError:  # older package name
            try:
                from duckduckgo_search import DDGS  # type: ignore
            except ImportError:
                self._ddgs_failures = 999
                return []
        try:
            results = DDGS().text(query, region="us-en", max_results=max_results) or []
        except Exception as exc:
            self._ddgs_failures += 1
            self.errors["ddgs"] = self.errors.get("ddgs", 0) + 1
            log.debug("ddgs failed for %r: %s", query, exc)
            return []
        return [
            SearchHit(
                url=r.get("href") or r.get("url", ""),
                title=r.get("title", ""),
                snippet=r.get("body", ""),
                query=query,
                engine="ddgs",
            )
            for r in results
            if r.get("href") or r.get("url")
        ]


def classify_url(url: str) -> Optional[str]:
    """Return the review-platform label for a URL we can research, else None."""
    u = url.lower()
    if "bbb.org/us/" in u and "/profile/" in u:
        return "BBB"
    if "trustpilot.com/review/" in u:
        return "Trustpilot"
    if "agents.allstate.com/" in u:
        return "Allstate agent page"
    if "agents.farmers.com/" in u:
        return "Farmers agent page"
    if "statefarm.com/agent/us/" in u:
        return "State Farm agent page"
    if "agency.nationwide.com/" in u:
        return "Nationwide agent page"
    if "amfam.com/agents/" in u or "agents.amfam.com/" in u:
        return "American Family agent page"
    if "agents.libertymutual.com/" in u:
        return "Liberty Mutual agent page"
    if any(h in u for h in ("yelp.com", "google.com/maps", "facebook.com", "nextdoor.com")):
        return None  # see NOT_CRAWLED_PLATFORMS
    return None


def bbb_reviews_url(profile_url: str) -> list[str]:
    """BBB keeps reviews and complaints on sub-pages of the profile."""
    base = profile_url.split("?")[0].rstrip("/")
    for suffix in ("/customer-reviews", "/complaints", "/details", "/addressId"):
        if suffix in base:
            base = base.split(suffix)[0]
    return [base, base + "/customer-reviews", base + "/complaints"]
