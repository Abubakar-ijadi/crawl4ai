"""Find and validate publicly listed business emails.

Rules (Step 4): only addresses actually printed on a public page, each with
its source URL; never guessed from patterns; syntax-checked with
email-validator and MX-checked with dnspython (no SMTP probing).
"""

from __future__ import annotations

import html as htmllib
import logging
import re
from functools import lru_cache
from typing import Iterable
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .models import EmailHit, registrable_domain

log = logging.getLogger(__name__)

EMAIL_RE = re.compile(
    r"(?<![\w.+-])([a-z0-9][a-z0-9._%+-]{0,63}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})*\.[a-z]{2,24})(?![\w-])",
    re.I,
)
# "name [at] domain [dot] com" style obfuscation
OBFUSCATED_RE = re.compile(
    r"\b([a-z0-9._%+-]{1,64})\s*(?:\[at\]|\(at\)|\{at\}| at )\s*([a-z0-9-]{1,63})\s*(?:\[dot\]|\(dot\)|\{dot\}| dot )\s*([a-z]{2,24})\b",
    re.I,
)

GENERIC_LOCALS = {
    "info", "contact", "office", "hello", "admin", "service", "services", "support",
    "sales", "help", "mail", "team", "customerservice", "customer.service", "enquiries",
    "inquiries", "quotes", "quote", "agency", "insurance", "frontdesk", "reception",
    "claims", "billing", "general",
}
JUNK_LOCALS = {"noreply", "no-reply", "donotreply", "do-not-reply", "example", "test",
               "username", "user", "email", "yourname", "name", "privacy", "abuse",
               "postmaster", "webmaster", "hostmaster", "dmca", "legal", "unsubscribe"}
JUNK_DOMAINS = {
    "example.com", "example.org", "domain.com", "email.com", "yourdomain.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com", "squarespace.com",
    "godaddy.com", "w3.org", "schema.org", "googleapis.com", "cloudflare.com",
    "bbb.org", "trustpilot.com", "yelp.com", "facebook.com", "google.com",
    "sentry.wixpress.com", "mysite.com", "company.com", "website.com",
}
FREEMAIL = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com",
    "me.com", "msn.com", "live.com", "comcast.net", "att.net", "sbcglobal.net",
    "verizon.net", "bellsouth.net", "ymail.com", "protonmail.com", "proton.me",
    "mail.com", "gmx.com", "cox.net", "charter.net",
}
# Carrier domains count as "the agency's own" for agent pages there.
CARRIER_EMAIL_DOMAINS = {
    "statefarm.com", "allstate.com", "farmersagent.com", "farmers.com", "nationwide.com",
    "amfam.com", "libertymutual.com", "progressive.com", "farmersinsurance.com",
}
FILE_EXT = re.compile(r"\.(png|jpe?g|gif|webp|svg|css|js|ico|bmp|tiff?)$", re.I)


def extract_emails(html: str, markdown: str = "") -> list[str]:
    """Every plausible address on a page, in order of appearance."""
    found: list[str] = []

    def add(e: str) -> None:
        e = e.strip().strip(".,;:()[]<>\"'").lower()
        if e and e not in found:
            found.append(e)

    if html:
        soup = BeautifulSoup(html, "lxml")
        for a in soup.select('a[href^="mailto:" i]'):
            addr = unquote(a.get("href", "")[7:]).split("?")[0]
            for part in addr.split(","):
                add(part)
        # Cloudflare email protection: data-cfemail hex
        for el in soup.select("[data-cfemail]"):
            dec = _decode_cfemail(el.get("data-cfemail", ""))
            if dec:
                add(dec)
        text = htmllib.unescape(soup.get_text(" "))
        raw = htmllib.unescape(html)
    else:
        text, raw = "", ""
    for blob in (text, markdown or "", raw):
        for m in EMAIL_RE.finditer(blob):
            add(m.group(1))
        for m in OBFUSCATED_RE.finditer(blob):
            add(f"{m.group(1)}@{m.group(2)}.{m.group(3)}")
    return [e for e in found if plausible(e)]


def _decode_cfemail(hexstr: str) -> str:
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i : i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def plausible(email: str) -> bool:
    if "@" not in email or FILE_EXT.search(email):
        return False
    local, _, domain = email.rpartition("@")
    if local in JUNK_LOCALS or domain in JUNK_DOMAINS:
        return False
    if any(domain.endswith("." + d) for d in JUNK_DOMAINS):
        return False
    if re.fullmatch(r"[0-9a-f]{16,}", local):  # tracking hashes
        return False
    if len(local) > 64 or domain.count(".") > 4:
        return False
    return True


def is_generic(email: str) -> bool:
    local = email.split("@")[0].lower()
    return local in GENERIC_LOCALS or bool(re.fullmatch(r"(info|office|contact)\d*", local))


def is_freemail(email: str) -> bool:
    return email.rsplit("@", 1)[-1].lower() in FREEMAIL


def syntax_ok(email: str) -> bool:
    try:
        from email_validator import EmailNotValidError, validate_email

        validate_email(email, check_deliverability=False)
        return True
    except EmailNotValidError:
        return False
    except Exception:
        return False


@lru_cache(maxsize=4096)
def has_mx(domain: str) -> bool:
    """True when the domain publishes an MX record (no SMTP probing).

    Tries DNS-over-HTTPS (Google, then Cloudflare) because a cloud session's
    local DNS may be intercepted, then falls back to dnspython."""
    verdict = _mx_over_https(domain)
    if verdict is not None:
        return verdict
    try:
        import dns.resolver

        answers = dns.resolver.resolve(domain, "MX", lifetime=10)
        return any(str(r.exchange).strip(".") for r in answers)
    except Exception:
        return False


def _mx_over_https(domain: str) -> bool | None:
    import httpx

    for url, headers in (
        ("https://dns.google/resolve", {}),
        ("https://cloudflare-dns.com/dns-query", {"accept": "application/dns-json"}),
    ):
        try:
            r = httpx.get(url, params={"name": domain, "type": "MX"}, headers=headers, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception:
            continue
        if data.get("Status") not in (0, 3):  # 0 NOERROR, 3 NXDOMAIN
            continue
        answers = [a for a in data.get("Answer", []) if a.get("type") == 15]
        return any(str(a.get("data", "")).split()[-1].strip(".") for a in answers)
    return None


def classify_hits(
    emails: Iterable[str],
    source_url: str,
    agency_domain: str,
    source_kind: str,  # "agency" | "carrier" | "directory"
) -> list[EmailHit]:
    hits = []
    for e in emails:
        edomain = e.rsplit("@", 1)[-1]
        on_agency = bool(agency_domain) and (
            edomain == agency_domain or edomain.endswith("." + agency_domain)
            or registrable_domain(edomain) == registrable_domain(agency_domain)
        )
        confidence = "High" if source_kind in ("agency", "carrier") else "Medium"
        hits.append(
            EmailHit(
                email=e,
                source_url=source_url,
                confidence=confidence,
                on_agency_domain=on_agency or edomain in CARRIER_EMAIL_DOMAINS,
                generic=is_generic(e),
            )
        )
    return hits


def choose_email(hits: list[EmailHit], allow_freemail: bool, taken: set[str]) -> EmailHit | None:
    """Best verified address: High before Medium, personal before generic,
    agency-domain before others. Each must pass syntax + MX."""
    def rank(h: EmailHit) -> tuple:
        return (
            0 if h.confidence == "High" else 1,
            0 if h.on_agency_domain else 1,
            1 if h.generic else 0,
        )

    seen = set()
    for h in sorted(hits, key=rank):
        if h.email in seen or h.email in taken:
            continue
        seen.add(h.email)
        if is_freemail(h.email) and not allow_freemail:
            continue
        if not syntax_ok(h.email):
            continue
        if not has_mx(h.email.rsplit("@", 1)[-1]):
            continue
        return h
    return None
