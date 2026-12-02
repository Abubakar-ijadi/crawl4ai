"""Turn a review/locator page into a Candidate, then research the agency site."""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .crawl import Fetcher, Page, host_of
from .emails import classify_hits, extract_emails
from .models import Candidate, PlatformStat, normalize_phone, registrable_domain
from .reviews import aggregate_from_text, business_from_json, extract_reviews, json_blobs
from .search import US_STATES

log = logging.getLogger(__name__)

STATE_CODES = set(US_STATES)
STATE_BY_NAME = {v.lower(): k for k, v in US_STATES.items()}

CARRIERS = {
    "State Farm": ("statefarm.com", r"\bstate ?farm\b"),
    "Allstate": ("allstate.com", r"\ballstate\b"),
    "Farmers": ("farmers.com", r"\bfarmers insurance\b|\bfarmers agent\b"),
    "Nationwide": ("nationwide.com", r"\bnationwide (?:insurance|agent|agency)\b"),
    "American Family": ("amfam.com", r"\bamerican family insurance\b|\bamfam\b"),
    "Liberty Mutual": ("libertymutual.com", r"\bliberty mutual (?:agent|insurance agent)\b"),
    "Progressive": ("progressive.com", r"\bprogressive (?:agent|advantage agency)\b"),
}
# Names that are carriers / national call centres, not local agencies.
HQ_NAMES = re.compile(
    r"^(?:state farm|allstate|geico|progressive|farmers insurance|nationwide|liberty mutual|"
    r"american family|usaa|travelers|the hartford|esurance|root insurance|lemonade|"
    r"the general|direct auto|insurify|policygenius|selectquote|ehealth|goosehead insurance)"
    r"(?: insurance)?(?: company| group| corporation| exchange)?(?:,? inc\.?)?$",
    re.I,
)
HQ_DOMAINS = {
    "geico.com", "progressive.com", "usaa.com", "travelers.com", "thehartford.com",
    "esurance.com", "root.com", "lemonade.com", "thegeneral.com", "insurify.com",
    "policygenius.com", "selectquote.com", "ehealthinsurance.com", "goosehead.com",
    "libertymutual.com", "nationwide.com", "allstate.com", "statefarm.com",
    "farmers.com", "amfam.com",
}
OTHER_CARRIERS = [
    "progressive", "travelers", "safeco", "the hartford", "nationwide", "liberty mutual",
    "erie", "auto-owners", "cincinnati", "encompass", "mercury", "foremost", "hanover",
    "chubb", "kemper", "national general", "berkshire hathaway", "utica", "westfield",
    "grange", "openly", "branch", "stillwater", "geico", "allied", "main street america",
]

LINES = {
    "auto": r"\bauto(?:mobile)? insurance\b|\bcar insurance\b",
    "home": r"\bhome(?:owners?)? insurance\b",
    "life": r"\blife insurance\b",
    "commercial": r"\bcommercial insurance\b|\bbusiness insurance\b|\bgeneral liability\b",
    "health": r"\bhealth insurance\b",
    "Medicare": r"\bmedicare\b",
    "renters": r"\brenters? insurance\b",
    "workers' comp": r"\bworkers'? comp",
    "motorcycle/RV/boat": r"\bmotorcycle\b|\b(?:rv|boat) insurance\b",
    "umbrella": r"\bumbrella\b",
    "flood": r"\bflood insurance\b",
}

CONTACT_HINTS = re.compile(
    r"contact|about|team|staff|our-agents|agents|meet|people|leadership|who-we-are|location", re.I
)
NAME_WORD = r"[A-Z][a-zA-Z'\-]+"
PERSON = rf"(?:(?:Mr|Mrs|Ms|Dr)\.? )?({NAME_WORD}(?: [A-Z]\.)?(?: {NAME_WORD}){{1,2}})"
ROLE = r"(?:Agency Owner|Owner|Principal(?: Agent)?|President|Founder|Agency Principal|Managing Partner|CEO)"
_PERSON_ROLE = [
    re.compile(PERSON + r"\s*(?:,|-|–|—|\||:)?\s*(?:the )?" + ROLE + r"\b"),
    re.compile(ROLE + r"\s*(?:,|-|–|—|\||:)\s*" + PERSON),
    re.compile(r"Business Management\s*:?\s*" + PERSON),
    re.compile(r"Principal Contacts?\s*:?\s*" + PERSON),
]
NOT_NAME = re.compile(
    r"\b(?:Insurance|Agency|Agent|Home|Auto|Contact|About|Our|Team|Group|Services|Financial|"
    r"Business|Management|Customer|Reviews?|Life|Health|Office|Company|Click|Read|More|Call|"
    r"Get|Quote|Privacy|Policy|Terms|The|And|State|Farm|Allstate|Farmers|Nationwide|Owner|"
    r"Principal|President|Founder|Welcome|Meet|Local|Family|Us|Today|Now|Here|Your|We|Free|With|For|From|New|Best|Info|Email|Phone|Hours|Open|Closed|Monday|Friday)\b"
)
ADDR_RE = re.compile(
    r"([A-Z][A-Za-z .'\-]{1,40}),\s*(" + "|".join(sorted(STATE_CODES)) + r")\.?\s+(\d{5})(?:-\d{4})?\b"
)
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})\b")
CLOSED_RE = re.compile(
    r"\b(?:out of business|permanently closed|no longer in business|business is closed|"
    r"this business has closed|closed permanently)\b",
    re.I,
)
TITLE_CARRIER_RE = re.compile(
    r"^\s*(?P<name>[A-Z][\w.'\- ]{2,60}?)\s*[-|–—,]\s*(?P<carrier>Allstate|State Farm|Farmers|"
    r"Nationwide|American Family|Liberty Mutual)\b",
    re.I,
)


# ---------------------------------------------------------------------------
def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "lxml")


def _text(soup: BeautifulSoup) -> str:
    return soup.get_text(" ", strip=True)


def clean_person(name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip(" ,.-|")
    if not name or NOT_NAME.search(name):
        return ""
    parts = name.split()
    if not (2 <= len(parts) <= 4):
        return ""
    return name


def find_person(text: str) -> str:
    for rx in _PERSON_ROLE:
        for m in rx.finditer(text):
            words = m.group(1).split()
            # "Meet Maria Lopez, Owner" -> drop leading non-name words
            while len(words) >= 2:
                p = clean_person(" ".join(words))
                if p:
                    return p
                words = words[1:]
    return ""


def find_phone(soup: BeautifulSoup, text: str) -> str:
    for a in soup.select('a[href^="tel:" i]'):
        d = normalize_phone(a.get("href", "")[4:])
        if d:
            return format_phone(d)
    m = PHONE_RE.search(text)
    if m:
        return format_phone("".join(m.groups()))
    return ""


def format_phone(digits: str) -> str:
    d = normalize_phone(digits)
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if d else ""


def find_city_state(text: str) -> tuple[str, str]:
    m = ADDR_RE.search(text)
    if m:
        city = m.group(1).strip()
        # drop a leading street fragment ("123 Main St Springfield")
        city = re.sub(r"^.*\b(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Dr|Drive|Hwy|Suite \w+|Ste \w+|Ln|Way|Pkwy)\.?\s+", "", city)
        return city.strip(), m.group(2)
    return "", ""


def normalize_state(value: str) -> str:
    v = (value or "").strip()
    if v.upper() in STATE_CODES:
        return v.upper()
    return STATE_BY_NAME.get(v.lower(), "")


def detect_carrier(url: str, text: str, name: str) -> str:
    host = host_of(url)
    for carrier, (domain, _) in CARRIERS.items():
        if host.endswith(domain) or host.endswith("agents." + domain):
            return carrier
    blob = f"{name} {text[:5000]}"
    for carrier, (_, rx) in CARRIERS.items():
        if re.search(rx, name, re.I):
            return carrier
    if re.search(r"\bindependent (?:insurance )?(?:agency|agent|agents|broker)", blob, re.I):
        return "Independent"
    mentioned = {c for c in OTHER_CARRIERS if re.search(r"\b" + re.escape(c) + r"\b", text, re.I)}
    if len(mentioned) >= 3:
        return "Independent"
    for carrier, (_, rx) in CARRIERS.items():
        if len(re.findall(rx, text, re.I)) >= 3:
            return carrier
    return "Not stated"


def lines_of_business(text: str) -> list[str]:
    return [k for k, rx in LINES.items() if re.search(rx, text, re.I)]


# ---------------------------------------------------------------------------
def candidate_from_page(page: Page, platform: str, today: date) -> Optional[Candidate]:
    """Build a Candidate from a review page (BBB, Trustpilot, carrier page...)."""
    if not page.ok:
        return None
    soup = _soup(page.html)
    text = _text(soup)
    blobs = json_blobs(page.html)
    biz = business_from_json(blobs)

    title = (soup.title.get_text(" ", strip=True) if soup.title else "")
    h1 = soup.find("h1")
    h1t = h1.get_text(" ", strip=True) if h1 else ""

    name = biz.get("name") or ""
    person = biz.get("person") or ""
    carrier = ""
    m = TITLE_CARRIER_RE.match(title) or TITLE_CARRIER_RE.match(h1t)
    if platform.endswith("agent page"):
        carrier = platform.replace(" agent page", "")
        if m:
            person = person or clean_person(m.group("name"))
        if not name or HQ_NAMES.match(name.strip()):
            name = f"{person} - {carrier} Agency" if person else (h1t or title)
    if not name:
        name = h1t or title.split("|")[0].split(" - ")[0]
    if platform == "Trustpilot":
        name = re.sub(r"\s*(?:Reviews?|is rated).*$", "", name, flags=re.I)
    if platform == "BBB":
        name = re.sub(r"\s*\|\s*Better Business Bureau.*$", "", name, flags=re.I)
        name = re.sub(r"\s*\|\s*BBB.*$", "", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" -|")
    if not name or len(name) > 120:
        return None

    phone = format_phone(str(biz.get("phone") or "")) or find_phone(soup, text)
    city = (biz.get("city") or "").strip()
    state = normalize_state(biz.get("state") or "")
    if not (city and state):
        c2, s2 = find_city_state(text)
        city, state = city or c2, state or s2

    website = ""
    if platform.endswith("agent page"):
        website = page.final_url or page.url
    else:
        site = biz.get("website") or ""
        if site and not any(h in site for h in ("bbb.org", "trustpilot.com")):
            website = site
        else:
            website = _external_site_link(soup, page)

    rating, count = biz.get("rating"), biz.get("review_count")
    if rating is None or count is None:
        r2, c2 = aggregate_from_text(text[:20000])
        rating = rating if rating is not None else r2
        count = count if count is not None else c2

    person = person or find_person(text)
    cand = Candidate(
        agency_name=name,
        source_url=page.url,
        platform=platform,
        agent_name=person,
        carrier=carrier or detect_carrier(page.url, text, name),
        city=city,
        state=state,
        website=website,
        phone=phone,
        platforms=[PlatformStat(platform=platform, url=page.url, rating=rating, review_count=count)],
        reviews=extract_reviews(page.html, page.url, platform, today),
    )
    cand.out_of_business = bool(CLOSED_RE.search(text[:8000]))
    cand.is_carrier_hq = is_hq(cand)
    if biz.get("email"):
        kind = "carrier" if platform.endswith("agent page") else "directory"
        cand.emails += classify_hits([str(biz["email"]).lower()], page.url, cand.domain, kind)
    return cand


def _external_site_link(soup: BeautifulSoup, page: Page) -> str:
    for a in soup.find_all("a", href=True):
        label = (a.get_text(" ", strip=True) + " " + (a.get("aria-label") or "")).lower()
        href = a["href"]
        if not href.startswith("http"):
            continue
        if any(h in href for h in ("bbb.org", "trustpilot.com", "facebook.com", "twitter.com",
                                    "linkedin.com", "instagram.com", "google.com", "apple.com")):
            continue
        if "website" in label or "visit" in label:
            return href.split("?")[0]
    return ""


def is_hq(c: Candidate) -> bool:
    if HQ_NAMES.match(c.agency_name.strip()):
        return True
    dom = registrable_domain(c.website)
    if dom in HQ_DOMAINS and not c.platform.endswith("agent page"):
        return True
    if (c.review_count or 0) > 1500:
        return True  # national call centre volumes, not a local office
    return False


# ---------------------------------------------------------------------------
async def research_sites(fetcher: Fetcher, cands: list[Candidate], max_pages: int = 4) -> None:
    """Crawl each agency's website plus its contact/about/team pages for
    emails, the agent's name, lines of business and staff size.

    Works on a batch so one ``arun_many`` round covers many domains."""
    homes = {}
    for c in cands:
        if c.website:
            homes[id(c)] = c.website if c.website.startswith("http") else "https://" + c.website
    home_pages = await fetcher.fetch_many(homes.values())

    extra_urls: dict[int, list[str]] = {}
    for c in cands:
        url = homes.get(id(c))
        if not url:
            continue
        home = home_pages.get(url.split("#")[0].strip())
        if home is None or not home.ok:
            reason = (home.blocked or home.status or home.error[:40]) if home else "not fetched"
            c.notes.append(f"website unreachable ({reason})")
            continue
        if not c.platform.endswith("agent page"):
            extra_urls[id(c)] = _contact_links(home)[:max_pages]
    all_extra = [u for urls in extra_urls.values() for u in urls]
    extra_pages = await fetcher.fetch_many(all_extra) if all_extra else {}

    for c in cands:
        url = homes.get(id(c))
        if not url:
            continue
        home = home_pages.get(url.split("#")[0].strip())
        if home is None or not home.ok:
            continue
        pages = [home] + [
            extra_pages[u] for u in extra_urls.get(id(c), []) if u in extra_pages and extra_pages[u].ok
        ]
        _absorb_site_pages(c, home, pages)


def _absorb_site_pages(cand: Candidate, home: Page, pages: list[Page]) -> None:
    is_carrier_page = cand.platform.endswith("agent page")
    agency_domain = registrable_domain(home.final_url or home.url)
    text_all = ""
    team_text = ""
    for p in pages:
        soup = _soup(p.html)
        text = _text(soup)
        text_all += " " + text
        if re.search(r"team|staff|about|meet|people|agents", p.url, re.I):
            team_text += " " + text
        found = extract_emails(p.html, p.markdown)
        kind = "carrier" if is_carrier_page else "agency"
        cand.emails += classify_hits(found, p.final_url or p.url, agency_domain, kind)
        if not cand.phone:
            cand.phone = find_phone(soup, text)
        if not (cand.city and cand.state):
            c2, s2 = find_city_state(text)
            cand.city, cand.state = cand.city or c2, cand.state or s2
        if not cand.agent_name:
            biz = business_from_json(json_blobs(p.html))
            cand.agent_name = clean_person(biz.get("person", "")) or find_person(text)

    if text_all:
        cand.lines_of_business = lines_of_business(text_all)
        if cand.carrier in ("", "Not stated"):
            cand.carrier = detect_carrier(home.final_url or home.url, text_all, cand.agency_name)
        if team_text:
            roles = re.findall(
                r"\b(?:Licensed (?:Sales|Insurance) (?:Agent|Producer|Representative)|Account Manager|"
                r"Customer Service (?:Representative|Rep)|CSR|Producer|Office Manager|Agency Manager|"
                r"Sales (?:Agent|Producer)|Team Member|Service Specialist)\b",
                team_text,
            )
            if roles:
                cand.staff_count = min(len(roles) + 1, 60)


def _contact_links(page: Page) -> list[str]:
    base = page.final_url or page.url
    base_host = host_of(base)
    scored = []
    for link in page.internal_links:
        href = link.get("href") or ""
        label = link.get("text") or ""
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(base, href).split("#")[0]
        if host_of(url) != base_host or url.rstrip("/") == base.rstrip("/"):
            continue
        if re.search(r"\.(pdf|jpg|png|docx?)$", url, re.I):
            continue
        hint = f"{urlparse(url).path} {label}"
        if CONTACT_HINTS.search(hint):
            score = 0 if re.search(r"contact", hint, re.I) else 1 if re.search(r"team|staff|agents|meet", hint, re.I) else 2
            scored.append((score, url))
    seen, out = set(), []
    for _, u in sorted(scored):
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out
