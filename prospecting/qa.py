"""Step 6 quality checks. Returns problems instead of raising, so the run can
drop a bad row, backfill, and still report everything honestly."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .compose import similarity, split_body, word_count
from .config import ADDRESS_MISSING_LINE, Settings
from .emails import has_mx, syntax_ok
from .history import History
from .models import Candidate

BANNED = [
    (re.compile(r"\bcold[- ]call", re.I), "says 'cold call'"),
    (re.compile(r"\bai[- ]powered\b", re.I), "says 'AI-powered'"),
    (re.compile(r"\bplatform\b(?! reviews)", re.I), "tech language 'platform'"),
    (re.compile(r"\bNLP\b"), "tech language 'NLP'"),
    (re.compile(r"\banswering service\b", re.I), "positions as answering service"),
    (re.compile(r"\bchat ?bot\b", re.I), "positions as chatbot"),
    (re.compile(r"\blead (?:list|seller|gen)", re.I), "positions as lead seller"),
    (re.compile(r"\$\s?\d|\bdiscount\b|\bper month\b|/mo\b", re.I), "mentions price/discount"),
]
PLACEHOLDER = re.compile(r"\{[a-z_]+\}|\[[A-Z][A-Z _]+\]|\bTODO\b|\bXXX\b|lorem", re.I)

TOP_METROS = {
    "new york", "los angeles", "chicago", "houston", "phoenix", "philadelphia",
    "san antonio", "san diego", "dallas", "austin", "jacksonville", "fort worth",
    "san jose", "columbus", "charlotte", "indianapolis", "san francisco", "seattle",
    "denver", "oklahoma city", "nashville", "washington", "el paso", "las vegas",
    "boston", "detroit", "portland", "louisville", "memphis", "baltimore",
    "milwaukee", "albuquerque", "tucson", "fresno", "sacramento", "mesa",
    "kansas city", "atlanta", "omaha", "colorado springs", "raleigh", "miami",
    "virginia beach", "long beach", "oakland", "minneapolis", "tulsa", "bakersfield",
    "tampa", "arlington", "orlando", "cleveland", "pittsburgh", "st. louis",
    "saint louis", "cincinnati", "salt lake city", "brooklyn", "queens", "bronx",
}


@dataclass
class RowIssue:
    agency: str
    problems: list[str]


@dataclass
class QAReport:
    row_issues: list[RowIssue] = field(default_factory=list)
    list_issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metro_count: int = 0
    small_town_count: int = 0

    @property
    def ok(self) -> bool:
        return not self.row_issues and not self.list_issues


def check_row(c: Candidate, settings: Settings) -> list[str]:
    p: list[str] = []
    e = c.chosen_email
    if e is None:
        return ["no verified email"]
    if not e.source_url:
        p.append("email has no source URL")
    if not syntax_ok(e.email):
        p.append("email fails syntax check")
    if not has_mx(e.email.rsplit("@", 1)[-1]):
        p.append("email domain has no MX record")
    if len(c.complaints) < settings.min_call_complaints:
        p.append("fewer than 2 dated call complaints")
    for comp in c.complaints[:2]:
        if not comp.review.url or not comp.review.date:
            p.append("evidence missing URL or date")
        if word_count(comp.excerpt) >= 25:
            p.append("excerpt is 25+ words")
    if not c.subject or not c.body:
        p.append("missing subject or body")
    else:
        if word_count(c.subject) >= 7:
            p.append("subject is 7+ words")
        if c.subject != c.subject.lower():
            p.append("subject not lowercase")
        core = split_body(c.body)
        wc = word_count(core)
        if not 80 <= wc <= 120:
            p.append(f"body is {wc} words (needs 80-120)")
        leftover = PLACEHOLDER.findall(c.body.replace(ADDRESS_MISSING_LINE, ""))
        if leftover:
            p.append(f"placeholder left: {leftover[0]}")
        for rx, why in BANNED:
            if rx.search(c.body) or rx.search(c.subject):
                p.append(why)
        if settings.company_address and ADDRESS_MISSING_LINE in c.body:
            p.append("address placeholder present although COMPANY_ADDRESS is set")
    if not c.state:
        p.append("state unknown")
    if not c.agency_name:
        p.append("agency name missing")
    return p


def check_list(rows: list[Candidate], settings: Settings, history: History) -> QAReport:
    rep = QAReport()
    for c in rows:
        problems = check_row(c, settings)
        if history.seen(c):
            problems.append("already delivered in an earlier week")
        if problems:
            rep.row_issues.append(RowIssue(c.agency_name, problems))

    for label, keyf in (
        ("agency", lambda c: c.name_key),
        ("email", lambda c: c.chosen_email.email if c.chosen_email else ""),
        ("domain", lambda c: c.domain),
        ("phone", lambda c: c.phone_digits),
    ):
        counts = Counter(k for k in map(keyf, rows) if k)
        dups = [k for k, n in counts.items() if n > 1]
        if dups:
            rep.list_issues.append(f"duplicate {label}: {', '.join(dups[:5])}")

    states = Counter(c.state for c in rows)
    over = [s for s, n in states.items() if n > settings.max_per_state]
    if over:
        rep.list_issues.append(f"more than {settings.max_per_state} agents in: {', '.join(over)}")
    if len(rows) < settings.target_count:
        rep.warnings.append(f"only {len(rows)} of {settings.target_count} prospects qualified")
    if len(states) < settings.min_states:
        rep.warnings.append(f"only {len(states)} states covered (target {settings.min_states}+)")

    rep.metro_count = sum(1 for c in rows if c.city.lower() in TOP_METROS)
    rep.small_town_count = len(rows) - rep.metro_count
    if rows and (rep.metro_count == 0 or rep.small_town_count == 0):
        rep.warnings.append("no mix of big metros and smaller towns")

    # Template sameness.
    bodies = [split_body(c.body) for c in rows]
    worst = 0.0
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            worst = max(worst, similarity(bodies[i], bodies[j]))
    if worst > 0.7:
        rep.list_issues.append(f"two emails are too similar (3-gram overlap {worst:.0%})")
    return rep
