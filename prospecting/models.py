"""Data classes passed between pipeline stages."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional
from urllib.parse import urlparse


@dataclass
class Review:
    text: str
    url: str
    platform: str
    date: Optional[date] = None
    rating: Optional[float] = None  # 1-5 when the page exposes it


@dataclass
class Complaint:
    review: Review
    categories: list[str]
    excerpt: str  # verbatim, under 25 words
    severe: bool = False


@dataclass
class EmailHit:
    email: str
    source_url: str
    confidence: str  # "High" | "Medium"
    on_agency_domain: bool = False
    generic: bool = False  # info@, contact@, ...


@dataclass
class PlatformStat:
    platform: str
    url: str
    rating: Optional[float] = None
    review_count: Optional[int] = None


@dataclass
class Candidate:
    agency_name: str
    source_url: str  # the review/locator page we found it on
    platform: str
    agent_name: str = ""
    carrier: str = ""
    city: str = ""
    state: str = ""  # two-letter code
    website: str = ""
    phone: str = ""
    platforms: list[PlatformStat] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    complaints: list[Complaint] = field(default_factory=list)
    emails: list[EmailHit] = field(default_factory=list)
    chosen_email: Optional[EmailHit] = None
    lines_of_business: list[str] = field(default_factory=list)
    staff_count: Optional[int] = None
    independent_signals: bool = False
    out_of_business: bool = False
    is_carrier_hq: bool = False
    pain_score: float = 0.0
    summary: str = ""
    subject: str = ""
    body: str = ""
    notes: list[str] = field(default_factory=list)

    # ----- identity helpers (dedupe on name, phone, domain) -----
    @property
    def domain(self) -> str:
        return registrable_domain(self.website)

    @property
    def phone_digits(self) -> str:
        return normalize_phone(self.phone)

    @property
    def name_key(self) -> str:
        return normalize_name(self.agency_name)

    @property
    def rating(self) -> Optional[float]:
        rated = [p for p in self.platforms if p.rating is not None]
        if not rated:
            return None
        total = sum((p.review_count or 1) for p in rated)
        return round(sum(p.rating * (p.review_count or 1) for p in rated) / total, 1)

    @property
    def review_count(self) -> Optional[int]:
        counts = [p.review_count for p in self.platforms if p.review_count is not None]
        return sum(counts) if counts else None

    @property
    def issue_categories(self) -> list[str]:
        from .config import ISSUE_CATEGORIES

        seen = {c for comp in self.complaints for c in comp.categories}
        return [c for c in ISSUE_CATEGORIES if c in seen]


_NAME_STOP = re.compile(
    r"\b(the|inc|llc|l\.l\.c|co|corp|corporation|company|agency|agencies|insurance|ins|"
    r"group|services|financial|and|of|pllc|ltd)\b"
)


def normalize_name(name: str) -> str:
    n = (name or "").lower().replace("&", " and ")
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    n = _NAME_STOP.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


# Hosts where the agency is a sub-page, not the whole domain. Dedupe on the
# full path prefix for these instead of the shared domain.
SHARED_HOSTS = {
    "agents.allstate.com",
    "agents.farmers.com",
    "statefarm.com",
    "agency.nationwide.com",
    "agents.amfam.com",
    "agents.libertymutual.com",
    "facebook.com",
    "sites.google.com",
}


def registrable_domain(url: str) -> str:
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in SHARED_HOSTS or any(host.endswith("." + h) for h in SHARED_HOSTS):
        path = urlparse(url).path.rstrip("/").lower()
        return f"{host}{path}"
    parts = host.split(".")
    if len(parts) > 2 and parts[-2] in {"co", "com", "net", "org"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
