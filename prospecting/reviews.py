"""Read reviews off a crawled page and find call/communication complaints.

Extraction order (first one that yields dated reviews wins, results merged):
1. JSON-LD ``Review`` objects (Yext-powered carrier agent pages, many sites)
2. Embedded app-state JSON (``__NEXT_DATA__`` etc., e.g. Trustpilot)
3. Platform CSS schemas through crawl4ai's ``JsonCssExtractionStrategy``
4. A generic DOM heuristic: smallest blocks of text that carry a date
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

from bs4 import BeautifulSoup

from .config import ISSUE_CATEGORIES
from .models import Complaint, Review

# ---------------------------------------------------------------------------
# Complaint classification
# ---------------------------------------------------------------------------
_CAT_PATTERNS: dict[str, list[str]] = {
    "missed calls": [
        r"\bmissed (?:my |our |the )?calls?\b",
        r"\b(?:nobody|no one|no-one|never) pick(?:s|ed)? up\b",
        r"\b(?:didn'?t|doesn'?t|don'?t|won'?t|wouldn'?t) (?:ever )?pick up\b",
        r"\bcalls? (?:go|went|goes) unanswered\b",
    ],
    "phone not answered": [
        r"\b(?:no ?one|nobody|no-one) (?:ever )?answer(?:s|ed)?\b",
        r"\bnever answer(?:s|ed)?\b",
        r"\b(?:didn'?t|doesn'?t|don'?t|won'?t|wouldn'?t) (?:ever )?answer\b",
        r"\bnot answering\b",
        r"\bphone (?:just )?(?:rings|rang)\b",
        r"\b(?:can'?t|cannot|couldn'?t|could not|unable to|impossible to|hard to|difficult to) (?:ever )?(?:reach|get a ?hold of|get ahold of|get in touch with|get through to|contact)\b",
        r"\bhard to get (?:a ?hold|ahold|in touch)\b",
    ],
    "voicemail full or not returned": [
        r"\b(?:voice ?mail|mailbox|voice ?mail box) (?:is|was|always|being)? ?(?:always )?full\b",
        r"\bleft (?:a |several |multiple |numerous |many |\d+ |two |three |four |five )?(?:voice ?mails?|messages?|vm'?s?)\b",
        r"\b(?:voice ?mails?|messages?) (?:were |was |are )?(?:never|not) returned\b",
    ],
    "no callback / slow callback": [
        r"\bnever (?:called|call|calls|got a call) (?:me |us )?back\b",
        r"\b(?:no|never got a|never received a) (?:call ?back|return call|returned call)\b",
        r"\b(?:didn'?t|doesn'?t|don'?t|won'?t|wouldn'?t|did not|does not) (?:ever )?(?:call|calls) (?:me |us )?back\b",
        r"\bnever return(?:s|ed)? (?:my |our |any |phone )?(?:calls?|messages?|voice ?mails?)\b",
        r"\b(?:won'?t|doesn'?t|don'?t|didn'?t) return (?:my |our |any |phone )?(?:calls?|messages?)\b",
        r"\bnever heard back\b",
        r"\bstill waiting (?:for|on) (?:a |her |him |them |someone )?(?:call|response|reply)\b",
        r"\btook (?:\w+ )?(?:days|weeks|a week|forever) to (?:call|get back|respond|return)\b",
        r"\bslow to (?:respond|call back|return calls)\b",
    ],
    "long hold": [
        r"\bon hold for\b",
        r"\b(?:kept|put|left) (?:me |us )?on hold\b",
        r"\bhold (?:times?|for) (?:of )?(?:\d+|an hour|over|almost|nearly)\b",
        r"\b(?:\d+|an hour|hours) on hold\b",
    ],
    "hard to reach after hours": [
        r"\b(?:reach|call|contact|answer|get anyone|talk to)\w* [^.!?]{0,40}\b(?:after hours|after 5|weekends?|evenings?|lunch)\b",
        r"\b(?:after hours|on (?:the )?weekends?|evenings?)\b[^.!?]{0,40}\b(?:no one|nobody|no answer|closed|voicemail|couldn'?t reach)\b",
    ],
    "no follow-up on quote or claim": [
        r"\bnever follow(?:ed)?[ -]?up\b",
        r"\b(?:no|zero|poor|lack of) follow[ -]?up\b",
        r"\b(?:didn'?t|doesn'?t|don'?t|did not|does not) follow[ -]?up\b",
        r"\bnever (?:sent|got|received) (?:me |us )?(?:a |the |my )?quotes?\b",
        r"\b(?:quote|claim)\b[^.!?]{0,60}\b(?:never|no) (?:response|reply|call|update|follow)\w*\b",
        r"\bno (?:response|reply) (?:from|to)\b",
    ],
}
_COMPILED = {k: [re.compile(p, re.I) for p in v] for k, v in _CAT_PATTERNS.items()}

# A complaint must be about this agency. Comparisons that praise it against a
# former agent ("unlike my old agent who never called back") are skipped.
_CONTRAST = re.compile(
    r"\b(?:unlike|previous agent|old agent|former agent|last agent|other agenc|"
    r"other agents|before (?:i|we) (?:switched|found|came)|always (?:answer|call|return|pick))",
    re.I,
)

_SEVERE = re.compile(
    r"\b(?:switch(?:ed|ing)?|mov(?:ed|ing) (?:my|our|all)|went (?:with|to) another|"
    r"took (?:my|our) business|cancel(?:l)?(?:ed|ing)? (?:my|our|the)? ?polic|"
    r"(?:policy|coverage) (?:lapsed|was cancel)|lapse[ds]?|lost (?:my|our) (?:business|coverage|policy)|"
    r"(?:find|found|finding) (?:a |another |a new )(?:new )?(?:agent|agency)|"
    r"never again|do not recommend|don'?t recommend|would not recommend|wouldn'?t recommend|"
    r"(?:went|going) elsewhere|left (?:the|this) agency|dropped (?:them|this agency))\b",
    re.I,
)


def classify(text: str) -> list[str]:
    cats = []
    for sentence in split_sentences(text):
        if _CONTRAST.search(sentence):
            continue
        for cat, pats in _COMPILED.items():
            if cat not in cats and any(p.search(sentence) for p in pats):
                cats.append(cat)
    return [c for c in ISSUE_CATEGORIES if c in cats]


def is_severe(text: str) -> bool:
    return bool(_SEVERE.search(text))


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [p.strip() for p in parts if p.strip()]


def make_excerpt(text: str, max_words: int = 24) -> str:
    """Verbatim excerpt (under 25 words) around the first complaint phrase."""
    for sentence in split_sentences(text):
        if _CONTRAST.search(sentence):
            continue
        for pats in _COMPILED.values():
            for p in pats:
                m = p.search(sentence)
                if not m:
                    continue
                words = sentence.split()
                if len(words) <= max_words:
                    return sentence
                # word index where the match starts
                start_word = len(sentence[: m.start()].split())
                lo = max(0, start_word - (max_words - 4) // 2)
                hi = min(len(words), lo + max_words - 2)
                lo = max(0, hi - (max_words - 2))
                chunk = " ".join(words[lo:hi])
                return ("…" if lo > 0 else "") + chunk + ("…" if hi < len(words) else "")
    words = (text or "").split()
    return " ".join(words[: max_words - 1]) + ("…" if len(words) >= max_words else "")


def find_complaints(
    reviews: Iterable[Review], today: date, lookback_days: int
) -> list[Complaint]:
    cutoff = today - timedelta(days=lookback_days)
    out: list[Complaint] = []
    seen_text = set()
    for r in reviews:
        if r.date is None or r.date < cutoff or r.date > today + timedelta(days=1):
            continue
        if r.rating is not None and r.rating >= 4:
            continue
        key = re.sub(r"\W+", "", r.text.lower())[:200]
        if key in seen_text:
            continue
        cats = classify(r.text)
        if not cats:
            continue
        seen_text.add(key)
        out.append(
            Complaint(
                review=r,
                categories=cats,
                excerpt=make_excerpt(r.text),
                severe=is_severe(r.text),
            )
        )
    out.sort(key=lambda c: c.review.date, reverse=True)
    return out


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
_MONTHS = {
    m: i + 1
    for i, ms in enumerate(
        [
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in ms
}
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_PATTERNS = [
    ("iso", re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})")),
    ("mdy", re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2}|\d{2})\b")),
    ("mon_d_y", re.compile(_MON + r"\.? (\d{1,2})(?:st|nd|rd|th)?,? (20\d{2})\b", re.I)),
    ("d_mon_y", re.compile(r"\b(\d{1,2}) " + _MON + r"\.?,? (20\d{2})\b", re.I)),
    ("mon_y", re.compile(r"\b" + _MON + r"\.?,? (20\d{2})\b", re.I)),
    ("rel", re.compile(r"\b(\d+|a|an|one) (day|week|month|year)s? ago\b", re.I)),
]


def parse_date(text: str, today: date) -> Optional[date]:
    """Return the first date found in ``text`` (None if none or implausible)."""
    if not text:
        return None
    best: Optional[tuple[int, date]] = None
    for kind, rx in _DATE_PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        try:
            d = _to_date(kind, m, today)
        except (ValueError, KeyError):
            continue
        if d and date(2005, 1, 1) <= d <= today + timedelta(days=1):
            if best is None or m.start() < best[0]:
                best = (m.start(), d)
    return best[1] if best else None


def _to_date(kind: str, m: re.Match, today: date) -> Optional[date]:
    g = m.groups()
    if kind == "iso":
        return date(int(g[0]), int(g[1]), int(g[2]))
    if kind == "mdy":
        y = int(g[2])
        y = y + 2000 if y < 100 else y
        return date(y, int(g[0]), int(g[1]))
    if kind == "mon_d_y":
        return date(int(g[2]), _MONTHS[g[0].lower().rstrip(".")], int(g[1]))
    if kind == "d_mon_y":
        return date(int(g[2]), _MONTHS[g[1].lower().rstrip(".")], int(g[0]))
    if kind == "mon_y":
        return date(int(g[1]), _MONTHS[g[0].lower().rstrip(".")], 1)
    if kind == "rel":
        n = 1 if g[0].lower() in ("a", "an", "one") else int(g[0])
        days = {"day": 1, "week": 7, "month": 30, "year": 365}[g[1].lower()]
        return today - timedelta(days=n * days)
    return None


def parse_iso_like(value: Any, today: date) -> Optional[date]:
    if not value:
        return None
    s = str(value).strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return parse_date(s, today)


# ---------------------------------------------------------------------------
# Structured data
# ---------------------------------------------------------------------------
def json_blobs(html: str) -> list[Any]:
    """Parse JSON-LD and embedded JSON app state from <script> tags."""
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tag in soup.find_all("script"):
        typ = (tag.get("type") or "").lower()
        if typ not in ("application/ld+json", "application/json") and tag.get("id") != "__NEXT_DATA__":
            continue
        raw = tag.string or tag.get_text() or ""
        raw = raw.strip()
        if not raw or len(raw) > 5_000_000:
            continue
        try:
            out.append(json.loads(raw))
        except ValueError:
            continue
    return out


def walk(obj: Any) -> Iterable[dict]:
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def _types(d: dict) -> set[str]:
    t = d.get("@type")
    if isinstance(t, list):
        return {str(x).lower() for x in t}
    return {str(t).lower()} if t else set()


_TEXT_KEYS = ("reviewBody", "text", "body", "comment", "reviewText", "content", "description")
_DATE_KEYS = (
    "datePublished", "publishedDate", "dateCreated", "createdAt", "reviewDate",
    "date", "created", "submittedAt", "publishTime", "time",
)
_RATING_KEYS = ("ratingValue", "rating", "stars", "score")


def _first(d: dict, keys: Iterable[str]) -> Any:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def _rating_of(d: dict) -> Optional[float]:
    r = d.get("reviewRating")
    if isinstance(r, dict):
        r = r.get("ratingValue")
    if r is None:
        r = _first(d, _RATING_KEYS)
    if isinstance(r, dict):
        r = _first(r, _RATING_KEYS)
    try:
        v = float(r)
    except (TypeError, ValueError):
        return None
    return v if 0 < v <= 5 else None


def reviews_from_json(blobs: list[Any], url: str, platform: str, today: date) -> list[Review]:
    out = []
    for blob in blobs:
        for d in walk(blob):
            types = _types(d)
            text = _first(d, _TEXT_KEYS)
            if not isinstance(text, str):
                continue
            if "review" not in types and not any(k in d for k in ("reviewRating", "rating", "stars")):
                continue
            # Skip the business's own description / aggregate nodes.
            if types & {"localbusiness", "organization", "insuranceagency", "aggregaterating"}:
                continue
            text = BeautifulSoup(text, "lxml").get_text(" ", strip=True)
            if len(text) < 25:
                continue
            dval = _first(d, _DATE_KEYS)
            if isinstance(dval, dict):
                dval = _first(dval, ("publishedDate", "experiencedDate", "createdAt"))
            out.append(
                Review(
                    text=text,
                    url=url,
                    platform=platform,
                    date=parse_iso_like(dval, today),
                    rating=_rating_of(d),
                )
            )
    return out


def business_from_json(blobs: list[Any]) -> dict:
    """Name, phone, email, website, city, state and aggregate rating."""
    info: dict[str, Any] = {}
    for blob in blobs:
        for d in walk(blob):
            types = _types(d)
            if types & {
                "localbusiness", "insuranceagency", "organization", "professionalservice",
                "financialservice", "corporation",
            }:
                info.setdefault("name", d.get("name"))
                info.setdefault("phone", d.get("telephone"))
                info.setdefault("email", d.get("email"))
                url = d.get("url")
                if isinstance(url, str):
                    info.setdefault("website", url)
                addr = d.get("address")
                if isinstance(addr, list) and addr:
                    addr = addr[0]
                if isinstance(addr, dict):
                    info.setdefault("city", addr.get("addressLocality"))
                    info.setdefault("state", addr.get("addressRegion"))
                founder = d.get("founder") or d.get("employee")
                if isinstance(founder, dict) and founder.get("name"):
                    info.setdefault("person", founder["name"])
            if "person" in types and d.get("name") and d.get("jobTitle"):
                info.setdefault("person", d["name"])
            if "aggregaterating" in types or "aggregateRating" in d:
                agg = d if "aggregaterating" in types else d.get("aggregateRating")
                if isinstance(agg, dict):
                    try:
                        info.setdefault("rating", float(agg.get("ratingValue")))
                    except (TypeError, ValueError):
                        pass
                    cnt = agg.get("reviewCount") or agg.get("ratingCount")
                    try:
                        info.setdefault("review_count", int(str(cnt).replace(",", "")))
                    except (TypeError, ValueError):
                        pass
    return {k: v for k, v in info.items() if v not in (None, "")}


# Platform CSS schemas, run through crawl4ai's JsonCssExtractionStrategy.
# Class names on these sites change; the JSON and DOM fallbacks cover gaps.
CSS_SCHEMAS: dict[str, dict] = {
    "Trustpilot": {
        "name": "trustpilot_reviews",
        "baseSelector": "article[data-service-review-card-paper], section[class*='reviewContentwrapper'] , article",
        "fields": [
            {"name": "text", "selector": "[data-service-review-text-typography], p", "type": "text"},
            {"name": "date", "selector": "time", "type": "attribute", "attribute": "datetime"},
            {"name": "rating", "selector": "[data-service-review-rating]", "type": "attribute",
             "attribute": "data-service-review-rating"},
        ],
    },
    "BBB": {
        "name": "bbb_reviews",
        "baseSelector": "li.card, div.card, li[class*='review'], div[class*='review-card'], div[class*='complaint']",
        "fields": [
            {"name": "text", "selector": "p, div[class*='text']", "type": "text"},
            {"name": "date", "selector": "p[class*='date'], span[class*='date'], time", "type": "text"},
            {"name": "rating", "selector": "[aria-label*='star' i], [title*='star' i]", "type": "attribute",
             "attribute": "aria-label"},
        ],
    },
}


def reviews_from_css(html: str, url: str, platform: str, today: date) -> list[Review]:
    schema = CSS_SCHEMAS.get(platform)
    if not schema:
        return []
    try:
        from crawl4ai import JsonCssExtractionStrategy

        items = JsonCssExtractionStrategy(schema).extract(url, html)
    except Exception:
        return []
    out = []
    for it in items or []:
        text = (it.get("text") or "").strip()
        if len(text) < 25:
            continue
        d = parse_iso_like(it.get("date"), today) or parse_date(text, today)
        out.append(
            Review(text=text, url=url, platform=platform, date=d, rating=_parse_star(it.get("rating")))
        )
    return out


def _parse_star(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    m = re.search(r"(\d(?:\.\d)?)", str(raw))
    if not m:
        return None
    v = float(m.group(1))
    return v if 0 < v <= 5 else None


_STAR_TEXT = re.compile(r"(?:rated |rating[: ]+)?(\d(?:\.\d)?) (?:out of 5|/ ?5|stars?)\b", re.I)


def reviews_from_dom(html: str, url: str, platform: str, today: date) -> list[Review]:
    """Smallest page blocks that hold both a date and 40-3000 chars of text."""
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript", "nav", "footer", "header", "form", "svg"]):
        t.decompose()
    blocks = []
    for el in soup.find_all(["article", "li", "div", "section", "blockquote"]):
        text = el.get_text(" ", strip=True)
        if not (40 <= len(text) <= 3000):
            continue
        time_tag = el.find("time")
        d = None
        if time_tag is not None:
            d = parse_iso_like(time_tag.get("datetime") or time_tag.get_text(" ", strip=True), today)
        if d is None:
            d = parse_date(text[:400], today) or parse_date(text[-200:], today)
        if d is None:
            continue
        blocks.append((el, text, d))
    ids = {id(b[0]) for b in blocks}
    out = []
    for el, text, d in blocks:
        if any(id(desc) in ids for desc in el.find_all(True)):
            continue  # keep innermost blocks only
        rating = None
        for attr_el in [el] + el.find_all(True, limit=40):
            for attr in ("aria-label", "title", "data-rating", "alt"):
                v = attr_el.get(attr)
                if v and ("star" in str(v).lower() or attr == "data-rating"):
                    rating = _parse_star(v)
                    if rating:
                        break
            if rating:
                break
        if rating is None:
            m = _STAR_TEXT.search(text[:200])
            if m:
                rating = _parse_star(m.group(1))
        out.append(Review(text=_strip_dates(text), url=url, platform=platform, date=d, rating=rating))
    return out


def _strip_dates(text: str) -> str:
    """Drop date stamps from the start/end of a review block so excerpts
    quote only what the reviewer wrote."""
    for _ in range(3):
        changed = False
        for _, rx in _DATE_PATTERNS:
            m = rx.search(text)
            if m and (m.start() < 3 or m.end() > len(text) - 3):
                text = (text[: m.start()] + text[m.end():]).strip(" -|·,:")
                changed = True
        if not changed:
            break
    return text.strip()


def extract_reviews(html: str, url: str, platform: str, today: date) -> list[Review]:
    blobs = json_blobs(html)
    reviews = reviews_from_json(blobs, url, platform, today)
    reviews += reviews_from_css(html, url, platform, today)
    reviews += reviews_from_dom(html, url, platform, today)
    # de-duplicate by normalised text prefix, preferring dated entries
    best: dict[str, Review] = {}
    for r in reviews:
        key = re.sub(r"\W+", "", r.text.lower())[:120]
        cur = best.get(key)
        if cur is None or (cur.date is None and r.date is not None) or (
            cur.rating is None and r.rating is not None and cur.date == r.date
        ):
            best[key] = r
    return list(best.values())


_AGG_TEXT = re.compile(
    r"(\d\.\d{1,2})\s*(?:out of 5|/ ?5|stars?|★)?[^\d]{0,40}?(\d[\d,]*)\s+(?:customer |total )?(?:reviews|ratings)",
    re.I,
)


def aggregate_from_text(text: str) -> tuple[Optional[float], Optional[int]]:
    m = _AGG_TEXT.search(text or "")
    if not m:
        return None, None
    try:
        rating = float(m.group(1))
        count = int(m.group(2).replace(",", ""))
    except ValueError:
        return None, None
    if not (0 < rating <= 5) or count > 100_000:
        return None, None
    return rating, count
