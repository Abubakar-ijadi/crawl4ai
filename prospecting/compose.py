"""Write one personalised email per agent (Step 5).

The writer is deterministic (no paid LLM). Each email is assembled from the
agent's own facts (agency, city, platform, issue mix, lines of business,
carrier) and sentence variants chosen per issue. ``compose_all`` tries several
variant seeds per agent and keeps the one least similar to emails already
written, so no two read alike.
"""

from __future__ import annotations

import hashlib
import random
import re
from typing import Optional

from .config import (
    ADDRESS_MISSING_LINE,
    BOOKING_LINK,
    COMPANY_DOMAIN_LABEL,
    DEMO_PHONE,
    OPT_OUT_LINE,
    Settings,
)
from .models import Candidate

PROOF = {
    "peak": "Agencies commonly miss 30–60% of calls during peak periods.",
    "response": "Improving response time alone can increase booked conversations by 20–30%.",
    "recovered": "One recovered policy can pay for the service.",
    "speed": "When a shopper calls two or three agencies, they usually go with whoever answers first.",
}

# Which proof points fit which pain best (first = preferred).
PROOF_FOR = {
    "missed calls": ["peak", "speed", "recovered"],
    "phone not answered": ["speed", "peak", "response"],
    "voicemail full or not returned": ["response", "speed", "recovered"],
    "no callback / slow callback": ["response", "speed", "recovered"],
    "long hold": ["peak", "speed", "response"],
    "hard to reach after hours": ["speed", "peak", "recovered"],
    "no follow-up on quote or claim": ["recovered", "response", "speed"],
}

# Line 1: respectful observation (paraphrased theme, never a quote or name).
OBSERVATION = {
    "missed calls": [
        "I was reading {agency}'s reviews on {platform} and a few clients mentioned calls that didn't get picked up.",
        "Going through {platform} reviews for {agency} in {city}, I noticed a couple of people mention their calls going unanswered.",
        "A few recent {platform} reviews for {agency} mention calls that rang out, which usually means a busy office rather than a careless one.",
    ],
    "phone not answered": [
        "I was looking at {agency}'s {platform} reviews and a few clients mentioned trouble reaching the office by phone.",
        "Reading through {platform} reviews for your {city} office, I saw a couple of people say it was hard to get someone on the line.",
        "A few clients on {platform} mentioned they struggled to reach {agency} by phone, which tells me the phones are busier than the team.",
    ],
    "voicemail full or not returned": [
        "I noticed a few {platform} reviews for {agency} mention voicemails that waited a while for a reply.",
        "Reading {agency}'s {platform} reviews, a couple of clients mentioned leaving messages that didn't get a quick response.",
        "A few people reviewing your {city} office on {platform} mentioned voicemails sitting longer than they'd hoped.",
    ],
    "no callback / slow callback": [
        "I was reading {agency}'s {platform} reviews and a few clients mentioned waiting on a callback.",
        "A couple of recent {platform} reviews for your {city} office mention callbacks that took longer than people expected.",
        "Going through {platform} reviews for {agency}, I saw a few clients say they were left waiting to hear back.",
    ],
    "long hold": [
        "I noticed a few {platform} reviews for {agency} mention long holds when people called in.",
        "Reading your {city} office's {platform} reviews, a couple of callers mentioned waiting on hold longer than they wanted.",
        "A few clients on {platform} mentioned long hold times at {agency}, which usually means the phones are slammed at peak hours.",
    ],
    "hard to reach after hours": [
        "I was reading {agency}'s {platform} reviews and a few clients mentioned trouble reaching anyone after hours.",
        "A couple of {platform} reviews for your {city} office mention calls in the evening or on weekends that didn't reach a person.",
        "Going through {platform} reviews for {agency}, I noticed people mention it was hard to reach the office outside business hours.",
    ],
    "no follow-up on quote or claim": [
        "I was reading {agency}'s {platform} reviews and a few people mentioned quotes or claims that didn't get a follow-up.",
        "A couple of {platform} reviews for your {city} office mention waiting on a follow-up about a quote or claim.",
        "Going through {platform} reviews for {agency}, I saw a few clients say the follow-up didn't come as quickly as they hoped.",
    ],
}

SOFTENER = [
    "That's usually a sign of a busy, growing office, not a careless one.",
    "Every busy agency runs into this, especially at renewal season.",
    "No judgment there; a small team can only be on so many calls at once.",
    "",
    "",
]

# Line 2: business cost.
COST = [
    "For an agency, each of those moments can be a quote that goes to whoever answers first, or a renewal that quietly walks.",
    "In insurance, a missed ring is often a lost quote, and a slow callback can turn a loyal {lob} client into someone else's renewal.",
    "Those gaps tend to cost more than they look: shoppers move on to the next agency, and referrals dry up when people feel unheard.",
    "When {lob} shoppers can't get through, they rarely wait; the quote, the renewal and the referral usually go elsewhere.",
    "For {carrier_phrase} office, that can mean quotes landing with a competitor and renewals at risk before anyone notices.",
]

# Line 3: how Ijadi solves it.
SOLUTION = [
    "Ijadi gives you two AI voice employees: Sarah answers every call 24/7 and books the appointment on your calendar, and Lucas follows up on open quotes and renewals.",
    "We build AI voice employees for agencies. Sarah picks up every call, day or night, and books the appointment; Lucas calls back on quotes and renewals so nothing goes cold.",
    "With Ijadi, Sarah answers every call around the clock and books straight into your calendar, while Lucas works your open quotes and upcoming renewals.",
    "Ijadi's AI voice employees cover both sides: Sarah answers and books appointments 24/7, and Lucas follows up on quotes, renewals and old leads.",
]

EXTRAS = [
    "If a caller is ready to buy, Sarah can transfer them to your team live, mid-call.",
    "Every call comes with a summary, recording and transcript, so you see exactly what each person needed.",
    "Sarah speaks 29 languages, including Spanish.",
    "It runs on a flat monthly fee, with no per-call meter.",
]

CTA = [
    "Worth a 10-minute look next week?",
    "Open to a quick call on Thursday?",
    "Want to hear it first? Call {demo} and the AI will pick up.",
    "Worth a 10-minute look next week? If it's easier, you can grab a time here: {booking}",
    "Open to a quick call on Thursday? Or call {demo} to hear the AI answer right now.",
]

_SUFFIX = re.compile(r",?\s*\b(?:llc|l\.l\.c\.|inc\.?|incorporated|corp\.?|co\.|pllc|ltd\.?)\s*$", re.I)


def display_name(c: Candidate) -> str:
    name = c.agency_name.strip()
    m = re.match(r"^(.*?)\s+-\s+(?:Allstate|State Farm|Farmers|Nationwide|American Family|Liberty Mutual) Agency$", name)
    if m:
        name = f"{m.group(1)} Agency"
    name = re.sub(r"\s*[|].*$", "", name)
    for _ in range(2):
        name = _SUFFIX.sub("", name).strip(" ,")
    return name


def subject_name(c: Candidate) -> str:
    name = display_name(c)
    words = [w for w in name.split() if re.search(r"[A-Za-z0-9]", w)]
    if len(words) > 3:
        words = [w for w in words if w.lower() not in {"insurance", "agency", "services", "group", "&", "and", "the", "financial"}] or words
    return " ".join(words[:3]).lower()


def first_name(person: str) -> str:
    parts = [p for p in (person or "").split() if not re.fullmatch(r"(?i)(mr|mrs|ms|dr)\.?", p)]
    return parts[0] if parts else ""


def platform_phrase(c: Candidate) -> str:
    if c.platform.endswith("agent page"):
        return f"your {c.platform.replace(' agent page', '')} agent page"
    return c.platform


def lob_phrase(c: Candidate) -> str:
    lobs = [l for l in c.lines_of_business if l in ("auto", "home", "life", "commercial", "Medicare", "health")]
    if len(lobs) >= 2:
        return f"{lobs[0]} and {lobs[1]}"
    if lobs:
        return lobs[0]
    return "auto and home"


def carrier_phrase(c: Candidate) -> str:
    """'an Allstate', 'a State Farm', 'an independent', 'a local'."""
    if c.carrier and c.carrier not in ("Independent", "Not stated"):
        word = c.carrier
    elif c.carrier == "Independent":
        word = "independent"
    else:
        word = "local"
    return ("an " if word[0].lower() in "aeiou" else "a ") + word


SUBJECTS = {
    "missed calls": ["missed calls at {n}?", "calls slipping at {n}?", "who answers at {n}?"],
    "phone not answered": ["who answers at {n}?", "reaching {n} by phone", "missed calls at {n}?"],
    "voicemail full or not returned": ["the voicemail at {n}", "messages waiting at {n}?", "callbacks at {n}"],
    "no callback / slow callback": ["callbacks at {n}", "faster callbacks for {n}?", "waiting on {n}?"],
    "long hold": ["hold times at {n}", "busy phones at {n}?", "the hold queue at {n}"],
    "hard to reach after hours": ["after-hours calls at {n}", "evenings at {n}?", "who answers after 5 at {n}?"],
    "no follow-up on quote or claim": ["quote follow-ups at {n}", "open quotes at {n}?", "follow-ups at {n}"],
}


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def build_subject(c: Candidate, rng: random.Random) -> str:
    primary = (c.issue_categories or ["phone not answered"])[0]
    n = subject_name(c)
    options = SUBJECTS.get(primary, SUBJECTS["phone not answered"])[:]
    rng.shuffle(options)
    for opt in options:
        s = opt.format(n=n).lower()
        if word_count(s) <= 6:
            return s
    short = " ".join(n.split()[:2])
    return f"missed calls at {short}?"


def _fill(t: str, c: Candidate) -> str:
    return t.format(
        agency=display_name(c),
        city=c.city or "local",
        platform=platform_phrase(c),
        lob=lob_phrase(c),
        carrier_phrase=carrier_phrase(c),
        demo=DEMO_PHONE,
        booking=BOOKING_LINK,
    )


def build_body(c: Candidate, rng: random.Random) -> str:
    cats = c.issue_categories or ["phone not answered"]
    primary = cats[0]
    fn = first_name(c.agent_name)
    greet = rng.choice(["Hi {fn},", "Hello {fn},", "{fn},"]).format(fn=fn) if fn else f"Hi {display_name(c)} team,"

    obs = _fill(rng.choice(OBSERVATION[primary]), c)
    if not c.city:
        obs = obs.replace("your local office", f"{display_name(c)}").replace(" in local", "")
    soft = rng.choice(SOFTENER)
    cost_opts = COST[:] if c.carrier not in ("", "Not stated") else COST[:4]
    cost = _fill(rng.choice(cost_opts), c)
    sol = _fill(rng.choice(SOLUTION), c)
    proof_key = rng.choice(PROOF_FOR[primary][:2]) if rng.random() < 0.8 else PROOF_FOR[primary][2]
    proof = PROOF[proof_key]
    cta = _fill(rng.choice(CTA), c)
    extras = EXTRAS[:]
    rng.shuffle(extras)

    core = [obs] + ([soft] if soft else []) + [cost, sol, proof]

    def assemble(parts: list[str]) -> str:
        return f"{greet}\n\n" + " ".join(parts[:1 + bool(soft)]) + "\n\n" + " ".join(parts[1 + bool(soft):]) + f"\n\n{cta}"

    parts = core[:]
    text = assemble(parts)
    # Lengthen with optional, accurate capability lines until >= 80 words.
    while word_count(text) < 80 and extras:
        parts.append(extras.pop())
        text = assemble(parts)
    # Shorten if needed: drop the softener, then extras.
    if word_count(text) > 120 and soft:
        soft = ""
        parts = [p for p in parts if p not in SOFTENER]
        text = assemble(parts)
    while word_count(text) > 120 and len(parts) > 4:
        parts.pop()
        text = assemble(parts)
    return text


def signature(settings: Settings) -> str:
    footer_lines = []
    if settings.company_address:
        footer_lines += [settings.company_address, OPT_OUT_LINE]
    else:
        footer_lines += [OPT_OUT_LINE, ADDRESS_MISSING_LINE]
    return (
        f"\n\nBest,\n{settings.sender_name}\n{settings.sender_title}, Ijadi ({COMPANY_DOMAIN_LABEL})"
        + "\n\n--\n"
        + "\n".join(footer_lines)
    )


def split_body(full: str) -> str:
    """The part of an email that the 80-120 word rule applies to."""
    return full.split("\n\nBest,\n", 1)[0]


def _seed(c: Candidate, run_date: str, attempt: int) -> int:
    return int(hashlib.sha256(f"{c.agency_name}|{run_date}|{attempt}".encode()).hexdigest()[:12], 16)


def _shingles(text: str, k: int = 3) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {tuple(words[i : i + k]) for i in range(max(0, len(words) - k + 1))}


def similarity(a: str, b: str) -> float:
    sa, sb = _shingles(a), _shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def compose(c: Candidate, settings: Settings, attempt: int = 0) -> tuple[str, str]:
    rng = random.Random(_seed(c, settings.run_date, attempt))
    return build_subject(c, rng), build_body(c, rng) + signature(settings)


def compose_all(cands: list[Candidate], settings: Settings, tries: int = 16) -> None:
    written: list[str] = []
    subjects: set[str] = set()
    for c in cands:
        best: Optional[tuple[float, str, str]] = None
        for attempt in range(tries):
            subj, body = compose(c, settings, attempt)
            core = split_body(body)
            wc = word_count(core)
            if not (80 <= wc <= 120):
                continue
            sim = max((similarity(core, w) for w in written), default=0.0)
            penalty = 0.2 if subj in subjects else 0.0
            score = sim + penalty
            if best is None or score < best[0]:
                best = (score, subj, body)
            if score < 0.25:
                break
        if best is None:
            subj, body = compose(c, settings, 0)
            best = (1.0, subj, body)
        _, c.subject, c.body = best
        written.append(split_body(c.body))
        subjects.add(c.subject)


# ---------------------------------------------------------------------------
# Research summary (Step 3): size, lines of business, visible pain, cost.
# ---------------------------------------------------------------------------
COST_BY_ISSUE = {
    "missed calls": "inbound quote requests lost to faster competitors",
    "phone not answered": "inbound quote requests lost to whoever answers first",
    "voicemail full or not returned": "warm callers going cold while messages wait",
    "no callback / slow callback": "quotes and service requests going cold before the callback",
    "long hold": "callers abandoning before they reach someone",
    "hard to reach after hours": "evening and weekend shoppers going elsewhere",
    "no follow-up on quote or claim": "unclosed quotes and claim-driven churn at renewal",
}


def research_summary(c: Candidate) -> str:
    who = display_name(c)
    carrier = (
        f"{'an' if c.carrier[:1] in 'AEIOU' else 'a'} {c.carrier} agency"
        if c.carrier not in ("", "Not stated", "Independent")
        else "an independent agency" if c.carrier == "Independent" else "an insurance agency"
    )
    where = f" in {c.city}, {c.state}" if c.city and c.state else ""
    size = (
        f" with a team page listing roughly {c.staff_count} staff" if c.staff_count
        else " (team size not published)"
    )
    lob = ", ".join(c.lines_of_business[:4]) if c.lines_of_business else "personal lines (not itemised on site)"
    s1 = f"{who} is {carrier}{where}{size}, writing {lob}."
    n = len(c.complaints)
    cats = c.issue_categories
    newest = max((x.review.date for x in c.complaints), default=None)
    sev = sum(1 for x in c.complaints if x.severe)
    s2 = (
        f"{n} call/communication complaints in the last 18 months"
        f" (latest {newest.isoformat() if newest else 'n/a'}), mainly {', '.join(cats[:2]) or 'reachability'}"
        + (f"; {sev} mention leaving or switching agencies." if sev else ".")
    )
    s3 = f"Likely cost: {COST_BY_ISSUE.get(cats[0] if cats else 'phone not answered')}."
    return f"{s1} {s2} {s3}"
