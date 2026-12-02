"""Offline tests for the prospecting pipeline (no network).

Run:  python -m pytest prospecting/tests -q
"""

from __future__ import annotations

import asyncio
import csv
import random
from datetime import date, timedelta
from pathlib import Path

import pytest

from prospecting import compose, emails, qa
from prospecting.agency import candidate_from_page, find_city_state, find_person
from prospecting.config import ADDRESS_MISSING_LINE, ISSUE_CATEGORIES, OPT_OUT_LINE, Settings
from prospecting.crawl import Page, _rounds
from prospecting.history import History, append
from prospecting.models import Candidate, Complaint, EmailHit, Review, registrable_domain
from prospecting.reviews import (
    classify,
    extract_reviews,
    find_complaints,
    make_excerpt,
    parse_date,
)
from prospecting.scoring import pain_score
from prospecting.search import build_queries, classify_url

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 6)


def page(name: str, url: str) -> Page:
    html = (FIX / name).read_text()
    return Page(url=url, ok=True, status=200, final_url=url, html=html, markdown="")


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """MX lookups are network calls; pretend every domain has MX."""
    monkeypatch.setattr(emails, "has_mx", lambda d: True)
    monkeypatch.setattr(qa, "has_mx", lambda d: True)


# --------------------------------------------------------------------- reviews
@pytest.mark.parametrize(
    "text,expected",
    [
        ("I left a voicemail and nobody called me back.", {"voicemail full or not returned"}),
        ("They never called me back about the quote.", {"no callback / slow callback"}),
        ("Was on hold for 45 minutes.", {"long hold"}),
        ("No one answers the phone, ever.", {"phone not answered"}),
        ("Agent never followed up on my claim.", {"no follow-up on quote or claim"}),
        ("Impossible to reach anyone after hours or on weekends.", {"phone not answered", "hard to reach after hours"}),
    ],
)
def test_classify_finds_categories(text, expected):
    assert expected <= set(classify(text))


@pytest.mark.parametrize(
    "text",
    [
        "Great agent, always answers the phone and calls back the same day.",
        "Unlike my old agent who never called back, Sam is fantastic.",
        "Fair prices and a friendly office.",
    ],
)
def test_classify_ignores_praise(text):
    assert classify(text) == []


def test_parse_date_formats():
    assert parse_date("Reviewed 09/22/2026", TODAY) == date(2026, 9, 22)
    assert parse_date("March 3, 2026", TODAY) == date(2026, 3, 3)
    assert parse_date("2026-07-01T10:00:00Z", TODAY) == date(2026, 7, 1)
    assert parse_date("3 months ago", TODAY) == TODAY - timedelta(days=90)
    assert parse_date("no date here", TODAY) is None
    assert parse_date("12/30/2031", TODAY) is None  # future dates rejected


def test_excerpt_is_verbatim_and_short():
    text = (
        "I have been a customer for many years and generally liked the office staff and the pricing, "
        "but this spring I left several messages about my renewal and nobody ever called me back, "
        "which was really disappointing given how long I have been with them."
    )
    ex = make_excerpt(text)
    assert len(ex.split()) < 25
    assert "left several messages" in ex
    assert ex.strip("…") in text


def test_jsonld_reviews_and_complaint_window():
    p = page("allstate_agent.html", "https://agents.allstate.com/jordan-reyes-dayton-oh.html")
    reviews = extract_reviews(p.html, p.url, "Allstate agent page", TODAY)
    assert len(reviews) >= 4
    comps = find_complaints(reviews, TODAY, 548)
    # 5-star praise skipped, 2023 complaint outside 18 months skipped
    assert len(comps) == 2
    assert comps[0].review.date == date(2026, 10, 14)
    assert comps[0].severe  # "switching to another agency"


def test_dom_reviews_bbb():
    p = page("bbb_reviews.html", "https://www.bbb.org/us/id/sandpoint/profile/insurance-agency/lakeside-1296-1/customer-reviews")
    reviews = extract_reviews(p.html, p.url, "BBB", TODAY)
    comps = find_complaints(reviews, TODAY, 548)
    assert len(comps) == 2
    cats = {c for comp in comps for c in comp.categories}
    assert "long hold" in cats and "no follow-up on quote or claim" in cats
    assert all(comp.review.rating and comp.review.rating <= 2 for comp in comps)
    assert all(not comp.excerpt[:1].isdigit() for comp in comps)  # no date stamp in quotes


# ------------------------------------------------------------------ candidates
def test_candidate_from_carrier_page():
    p = page("allstate_agent.html", "https://agents.allstate.com/jordan-reyes-dayton-oh.html")
    c = candidate_from_page(p, "Allstate agent page", TODAY)
    assert c.agency_name == "Jordan Reyes Agency"
    assert c.carrier == "Allstate"
    assert (c.city, c.state) == ("Dayton", "OH")
    assert c.phone == "(937) 555-0142"
    assert c.rating == 3.1 and c.review_count == 42
    assert any(e.email == "jordanreyes@allstate.com" and e.confidence == "High" for e in c.emails)
    assert not c.is_carrier_hq


def test_candidate_from_bbb_profile():
    p = page("bbb_profile.html", "https://www.bbb.org/us/id/sandpoint/profile/insurance-agency/lakeside-1296-1")
    c = candidate_from_page(p, "BBB", TODAY)
    assert c.agency_name == "Lakeside Insurance Group LLC"
    assert (c.city, c.state) == ("Sandpoint", "ID")
    assert c.website == "https://www.lakesideinsgroup.com/"
    assert c.agent_name == "Dana Whitfield"
    assert c.rating == 2.3 and c.review_count == 11


def test_person_and_address_helpers():
    assert find_person("Meet Maria Lopez, Agency Owner, and her team") == "Maria Lopez"
    assert find_person("Contact Us Today Owner") == ""
    assert find_city_state("Office: 55 Elm St, Springfield, IL 62701") == ("Springfield", "IL")


# --------------------------------------------------------------------- emails
def test_extract_emails_variants():
    html = (FIX / "agency_contact.html").read_text()
    found = emails.extract_emails(html)
    assert "info@lakesideinsgroup.com" in found
    assert "dana@lakesideinsgroup.com" in found  # [at]/[dot] obfuscation
    assert "noreply@lakesideinsgroup.com" not in found
    assert all(not e.endswith(".png") for e in emails.extract_emails('<img src="logo@2x.png">'))


def test_cloudflare_email_decoding():
    # "a@b.co" encoded with key 0x42
    key = 0x42
    enc = f"{key:02x}" + "".join(f"{ord(ch) ^ key:02x}" for ch in "a@b.co")
    assert "a@b.co" in emails.extract_emails(f'<span data-cfemail="{enc}"></span>')
    assert emails._decode_cfemail(enc) == "a@b.co"


def test_choose_email_prefers_personal_and_skips_freemail_and_taken():
    hits = [
        EmailHit("info@agency.com", "https://agency.com/contact", "High", True, True),
        EmailHit("dana@agency.com", "https://agency.com/contact", "High", True, False),
        EmailHit("dana.w@gmail.com", "https://agency.com/contact", "High", False, False),
        EmailHit("owner@agency.com", "https://bbb.org/x", "Medium", True, False),
    ]
    assert emails.choose_email(hits, False, set()).email == "dana@agency.com"
    assert emails.choose_email(hits, False, {"dana@agency.com"}).email == "info@agency.com"
    only_free = [hits[2]]
    assert emails.choose_email(only_free, False, set()) is None


def test_no_guessed_emails():
    """The pipeline only uses addresses printed on a page: nothing is built
    from first.last@domain patterns."""
    html = "<p>Dana Whitfield, owner of lakesideinsgroup.com</p>"
    assert emails.extract_emails(html) == []


# --------------------------------------------------------------------- scoring
def _cand(i: int, rng: random.Random, n_complaints: int = 3, state: str = "TX") -> Candidate:
    names = ["Smith Insurance Agency LLC", "Jordan Reyes Agency", "Lone Star Insurance Group",
             "Peak Coverage", "Garcia & Sons Insurance Services Inc.", "The Miller Agency"]
    cats = rng.sample(ISSUE_CATEGORIES, rng.randint(1, 3))
    c = Candidate(
        agency_name=f"{rng.choice(names)} {i}",
        source_url=f"https://example{i}.org",
        platform=rng.choice(["BBB", "Trustpilot", "Allstate agent page"]),
        agent_name=rng.choice(["", "John Smith", "Maria Garcia"]),
        carrier=rng.choice(["Independent", "Allstate", "Not stated"]),
        city=rng.choice(["Austin", "Dayton", "Sandpoint"]),
        state=state,
        website=f"https://agency{i}.com",
        phone=f"(512) 555-{i:04d}",
        lines_of_business=rng.sample(["auto", "home", "life", "commercial"], 2),
    )
    for k in range(n_complaints):
        r = Review(text="They never called back.", url=f"https://example{i}.org/r",
                   platform="BBB", date=TODAY - timedelta(days=40 * (k + 1)), rating=1)
        c.complaints.append(Complaint(r, cats, "They never called back.", severe=(k == 0)))
    c.chosen_email = EmailHit(f"owner@agency{i}.com", f"https://agency{i}.com/contact", "High", True)
    return c


def test_pain_score_bounds_and_order():
    rng = random.Random(3)
    hi = _cand(1, rng, n_complaints=6)
    lo = _cand(2, rng, n_complaints=2)
    for comp in lo.complaints:
        comp.severe = False
        comp.review.date = TODAY - timedelta(days=500)
    s_hi, s_lo = pain_score(hi, TODAY), pain_score(lo, TODAY)
    assert 1 <= s_lo < s_hi <= 10


# --------------------------------------------------------------------- compose
def _settings(**kw) -> Settings:
    s = Settings()
    s.run_date = "2026-12-06"
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_compose_50_unique_valid_emails():
    rng = random.Random(7)
    states = ["TX", "OH", "ID", "FL", "GA", "NC", "AZ", "CO", "WA", "PA", "NY", "IL", "MI", "MN", "MO", "TN", "AL"]
    cands = [_cand(i, rng, state=states[i % len(states)]) for i in range(50)]
    s = _settings()
    compose.compose_all(cands, s)
    for c in cands:
        c.summary = compose.research_summary(c)
        assert qa.check_row(c, s) == [], (c.agency_name, qa.check_row(c, s), c.body)
        assert c.body.rstrip().endswith(ADDRESS_MISSING_LINE)
        assert OPT_OUT_LINE in c.body
        assert "cold call" not in c.body.lower()
    rep = qa.check_list(cands, s, History())
    assert not rep.list_issues, rep.list_issues


def test_compose_uses_company_address_when_set():
    c = _cand(1, random.Random(1))
    s = _settings(company_address="123 Example St, Austin, TX 78701")
    compose.compose_all([c], s)
    assert ADDRESS_MISSING_LINE not in c.body
    assert "123 Example St, Austin, TX 78701" in c.body
    assert qa.check_row(c, s) == []


def test_subject_rules():
    c = _cand(1, random.Random(2))
    c.agency_name = "Garcia & Sons Insurance Services Agency Group Inc."
    compose.compose_all([c], _settings())
    assert c.subject == c.subject.lower()
    assert len(c.subject.split()) < 7


# ------------------------------------------------------------------ qa/history
def test_history_blocks_repeats(tmp_path):
    rng = random.Random(5)
    c = _cand(9, rng)
    path = tmp_path / "history.csv"
    append(path, "2026-11-29", [c])
    h = History.load(path)
    assert h.seen(c)
    other = _cand(10, rng)
    assert not h.seen(other)
    other.phone = c.phone  # same phone, different name -> duplicate
    assert h.seen(other)
    rows = list(csv.DictReader(path.open()))
    assert rows[0]["email"] == "owner@agency9.com"


def test_state_cap_flagged():
    rng = random.Random(8)
    cands = [_cand(i, rng, state="TX") for i in range(6)]
    compose.compose_all(cands, _settings())
    rep = qa.check_list(cands, _settings(), History())
    assert any("more than 5" in x for x in rep.list_issues)


# ------------------------------------------------------------- crawl & search
def test_rounds_one_url_per_domain():
    urls = ["https://a.com/1", "https://a.com/2", "https://b.com/1", "https://a.com/3"]
    rounds = _rounds(urls)
    assert rounds[0] == ["https://a.com/1", "https://b.com/1"]
    for rnd in rounds:
        hosts = [u.split("/")[2] for u in rnd]
        assert len(hosts) == len(set(hosts))


def test_queries_spread_and_classify():
    qs = build_queries("2026-12-06", 60)
    assert len(qs) == 60
    states_named = {q.rsplit('" ', 1)[-1] for _, q in qs}
    assert len(states_named) >= 15
    assert classify_url("https://www.bbb.org/us/tx/austin/profile/insurance-agency/x-0825-1/customer-reviews") == "BBB"
    assert classify_url("https://www.yelp.com/biz/foo") is None


def test_registrable_domain_shared_hosts():
    assert registrable_domain("https://www.lakesideinsgroup.com/contact") == "lakesideinsgroup.com"
    a = registrable_domain("https://agents.allstate.com/jordan-reyes-dayton-oh.html")
    b = registrable_domain("https://agents.allstate.com/someone-else-austin-tx.html")
    assert a != b  # different agents on the same carrier host are not duplicates


# ------------------------------------------------------------- end to end
class FakeFetcher:
    def __init__(self, pages: dict[str, Page]):
        self.pages = pages
        self.blocked: dict = {}
        self.fetch_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def fetch(self, url, fresh=False):
        return (await self.fetch_many([url]))[url]

    async def fetch_many(self, urls, fresh=False):
        out = {}
        for u in urls:
            self.fetch_count += 1
            out[u] = self.pages.get(u) or Page(url=u, ok=False, status=404)
        return out


class FakeSearcher:
    def __init__(self, *_):
        self.errors = {}
        self.queries_run = 0

    async def search(self, q, max_results=20):
        from prospecting.search import SearchHit

        self.queries_run += 1
        return [
            SearchHit("https://agents.allstate.com/jordan-reyes-dayton-oh.html", "", "", q, "fake"),
            SearchHit("https://www.bbb.org/us/id/sandpoint/profile/insurance-agency/lakeside-1296-1", "", "", q, "fake"),
        ]


def _fake_world(monkeypatch):
    from prospecting import pipeline as pl

    bbb = "https://www.bbb.org/us/id/sandpoint/profile/insurance-agency/lakeside-1296-1"
    pages = {
        "https://agents.allstate.com/jordan-reyes-dayton-oh.html": page(
            "allstate_agent.html", "https://agents.allstate.com/jordan-reyes-dayton-oh.html"),
        bbb: page("bbb_profile.html", bbb),
        bbb + "/customer-reviews": page("bbb_reviews.html", bbb + "/customer-reviews"),
        "https://www.lakesideinsgroup.com/": page("agency_home.html", "https://www.lakesideinsgroup.com/"),
        "https://www.lakesideinsgroup.com/contact-us": page("agency_contact.html", "https://www.lakesideinsgroup.com/contact-us"),
        "https://www.lakesideinsgroup.com/our-team": page("agency_team.html", "https://www.lakesideinsgroup.com/our-team"),
    }
    pages["https://www.lakesideinsgroup.com/"].internal_links = [
        {"href": "/contact-us", "text": "Contact Us"},
        {"href": "/our-team", "text": "Our Team"},
        {"href": "/blog/post-1", "text": "Blog"},
    ]
    monkeypatch.setattr(pl, "Fetcher", lambda: FakeFetcher(pages))
    monkeypatch.setattr(pl, "Searcher", FakeSearcher)
    return pl


def test_pipeline_end_to_end_offline(tmp_path, monkeypatch):
    pl = _fake_world(monkeypatch)
    s = _settings(
        history_path=tmp_path / "history.csv",
        output_dir=tmp_path / "out",
        delivery="none",
        max_search_queries=3,
    )
    result = asyncio.run(pl.Pipeline(s).run())
    assert result["delivered"] == 2
    rows = list(csv.DictReader((tmp_path / "out" / "prospects-2026-12-06.csv").open()))
    by_agency = {r["Agency Name"]: r for r in rows}
    lake = by_agency["Lakeside Insurance Group LLC"]
    assert lake["Email"] == "dana@lakesideinsgroup.com"  # personal beats info@
    assert lake["Email Confidence"] == "High"
    assert lake["Carrier"] == "Independent"
    assert lake["Email Source URL"].endswith("/contact-us")
    assert "2026-09-22" in lake["Evidence (excerpt + URL + date)"]
    allstate = by_agency["Jordan Reyes Agency"]
    assert allstate["Email"] == "jordanreyes@allstate.com"
    assert float(rows[0]["Pain Score"]) >= float(rows[1]["Pain Score"])
    summary = (tmp_path / "out" / "summary-2026-12-06.md").read_text()
    assert "Shortfall: 2 of 50" in summary
    assert "COMPANY_ADDRESS is not set" in summary
    assert not (tmp_path / "history.csv").exists()  # dry run leaves history alone


# ------------------------------------------------------------------- slack
class FakeSlack:
    def __init__(self):
        self.calls = []

    def chat_postMessage(self, channel, text, **kw):
        self.calls.append(("post", channel))
        ch = "D999" if channel.startswith("U") else channel  # DM resolves to a D-channel
        return {"channel": ch, "ts": "1.0"}

    def files_upload_v2(self, channel, **kw):
        self.calls.append(("file", channel))

    def chat_getPermalink(self, channel, message_ts):
        return {"permalink": f"https://slack.test/{channel}/{message_ts}"}

    def chat_update(self, channel, ts, text):
        self.calls.append(("update", channel, text))


def test_slack_posts_channel_and_dm_with_links(tmp_path, monkeypatch):
    from prospecting import deliver

    fake = FakeSlack()
    monkeypatch.setattr(deliver, "_client", lambda s: fake)
    csv_path = tmp_path / "p.csv"
    csv_path.write_text("a,b\n")
    s = _settings(slack_bot_token="x", slack_channel_id="C123", slack_user_id="U456")
    res = deliver.post_summary(s, "summary", csv_path)
    assert res.channel_link == "https://slack.test/C123/1.0"
    assert res.dm_link == "https://slack.test/D999/1.0"
    assert ("file", "C123") in fake.calls and ("file", "D999") in fake.calls
    updates = [c for c in fake.calls if c[0] == "update"]
    assert len(updates) == 2 and all(res.channel_link in u[2] and res.dm_link in u[2] for u in updates)


def test_routine_mode_writes_slack_files_and_records_history_later(tmp_path, monkeypatch):
    pl = _fake_world(monkeypatch)
    s = _settings(
        history_path=tmp_path / "history.csv",
        output_dir=tmp_path / "out",
        runs_dir=tmp_path / "runs",
        delivery="routine",
        max_search_queries=3,
    )
    result = asyncio.run(pl.Pipeline(s).run())
    assert result["delivered"] == 2
    out = tmp_path / "out"
    slack_md = (out / "slack-summary-2026-12-06.md").read_text()
    assert "**Prospect table (Slack canvas):** CANVAS_URL" in slack_md
    assert "prospects/runs/prospects-2026-12-06.csv" in slack_md
    assert "*Total" not in slack_md and "**Shortfall" in slack_md
    canvas = (out / "canvas-2026-12-06.md").read_text()
    assert canvas.count("\n## ") == 2 and "**Subject:**" in canvas and "> Hi" in canvas
    assert (tmp_path / "runs" / "prospects-2026-12-06.csv").exists()
    # history only changes after the routine confirms the Slack posts
    assert not (tmp_path / "history.csv").exists()
    assert pl.record_history(s) == 0
    h = History.load(tmp_path / "history.csv")
    assert h.rows == 2
    assert not (out / "pending-history.csv").exists()
