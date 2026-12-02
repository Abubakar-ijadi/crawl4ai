"""Orchestrates Steps 1-7. Entry point: ``python -m prospecting.pipeline``.

Research and drafting only: this never emails a prospect.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import random
import re
import sys
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from . import deliver, history as history_mod
from .agency import candidate_from_page, research_sites
from .compose import compose_all, research_summary, split_body
from .config import ADDRESS_MISSING_LINE, Settings, today_ny
from .crawl import Fetcher, canonical
from .emails import choose_email, classify_hits, extract_emails
from .history import History
from .models import Candidate, PlatformStat
from .qa import QAReport, check_list, check_row
from .reviews import extract_reviews, find_complaints
from .scoring import pain_score
from .search import (
    NOT_CRAWLED_PLATFORMS,
    US_STATES,
    Searcher,
    bbb_reviews_url,
    build_queries,
    classify_url,
)

log = logging.getLogger("prospecting")

FAILURE_MARKER = "slack-alert-sent"


@dataclass
class Stats:
    queries: int = 0
    review_pages_found: int = 0
    screened: int = 0  # candidate agencies parsed from review pages
    pool: int = 0  # passed the review criteria (Step 2.1-2.2)
    researched: int = 0
    qualified: int = 0  # also has a verified email
    dropped_no_email: int = 0
    dropped_reasons: Counter = field(default_factory=Counter)
    spot_check_failures: list[str] = field(default_factory=list)
    platform_hits: Counter = field(default_factory=Counter)
    state_pool: Counter = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
class Pipeline:
    def __init__(self, settings: Settings):
        self.s = settings
        self.stats = Stats()
        self.history = History.load(settings.history_path)
        self.today: date = date.fromisoformat(settings.run_date) if settings.run_date else today_ny().date()
        self.started = time.monotonic()
        self.pool: list[Candidate] = []
        self.rejected_keys: set[str] = set()
        self.seen_review_urls: set[str] = set()

    def minutes(self) -> float:
        return (time.monotonic() - self.started) / 60

    # ---------------- Step 1-2: discovery ----------------
    async def discover(self, fetcher: Fetcher, searcher: Searcher, queries: list, until: int) -> None:
        """Run queries until the pool holds ``until`` review-qualified agencies."""
        queue: list[tuple[str, str]] = []
        while queries and len(self.pool) < until:
            if self.minutes() > self.s.discovery_budget_minutes:
                self.stats.notes.append(
                    f"discovery stopped at the {self.s.discovery_budget_minutes}-minute budget"
                )
                break
            label, q = queries.pop(0)
            hits = await searcher.search(q)
            self.stats.queries += 1
            for h in hits:
                platform = classify_url(h.url)
                if not platform:
                    continue
                url = canonical(h.url.split("?")[0])
                if platform == "BBB":
                    url = bbb_reviews_url(url)[0]
                if url in self.seen_review_urls:
                    continue
                self.seen_review_urls.add(url)
                self.stats.platform_hits[platform] += 1
                queue.append((url, platform))
            if len(queue) >= 12 or not queries:
                await self._process_review_pages(fetcher, queue)
                queue = []
            log.info(
                "query %d | pool %d/%d | %.0f min | %s",
                self.stats.queries, len(self.pool), until, self.minutes(), q,
            )
        if queue:
            await self._process_review_pages(fetcher, queue)

    async def _process_review_pages(self, fetcher: Fetcher, queue: list[tuple[str, str]]) -> None:
        urls: list[str] = []
        for url, platform in queue:
            urls.append(url)
            urls += _subpages(url, platform)
        pages = await fetcher.fetch_many(urls)
        self.stats.review_pages_found += len(queue)
        for url, platform in queue:
            page = pages.get(url)
            if page is None or not page.ok:
                continue
            cand = candidate_from_page(page, platform, self.today)
            if cand is None:
                continue
            for sub in _subpages(url, platform):
                sp = pages.get(sub)
                if sp is not None and sp.ok:
                    cand.reviews += extract_reviews(sp.html, sp.url, platform, self.today)
            if platform == "Trustpilot" and not cand.website:
                m = re.search(r"trustpilot\.com/review/([^/?#]+)", url)
                if m and "." in m.group(1):
                    cand.website = "https://" + m.group(1)
            # Directory pages (BBB, Trustpilot) may print an email too.
            if not platform.endswith("agent page"):
                cand.emails += classify_hits(
                    extract_emails(page.html, page.markdown), page.url, cand.domain, "directory"
                )
            self.stats.screened += 1
            self._consider(cand)

    def _consider(self, cand: Candidate) -> None:
        existing = self._match(cand)
        if existing is not None:
            _merge(existing, cand)
            existing.complaints = find_complaints(existing.reviews, self.today, self.s.lookback_days)
            existing.pain_score = pain_score(existing, self.today)
            return
        key = cand.name_key or cand.source_url
        if key in self.rejected_keys:
            return
        reason = None
        if cand.is_carrier_hq:
            reason = "carrier head office / national call centre"
        elif cand.out_of_business:
            reason = "not currently operating"
        elif cand.state and cand.state not in US_STATES:
            reason = "not US-based"
        elif self.history.seen(cand):
            reason = "already delivered in an earlier week"
        if reason is None:
            cand.complaints = find_complaints(cand.reviews, self.today, self.s.lookback_days)
            if len(cand.complaints) < self.s.min_call_complaints:
                reason = "fewer than 2 call complaints in the last 18 months"
        if reason:
            self.stats.dropped_reasons[reason] += 1
            self.rejected_keys.add(key)
            return
        cand.pain_score = pain_score(cand, self.today)
        self.pool.append(cand)
        self.stats.state_pool[cand.state or "?"] += 1

    def _match(self, cand: Candidate) -> Optional[Candidate]:
        for c in self.pool:
            if (cand.name_key and cand.name_key == c.name_key) or (
                cand.phone_digits and cand.phone_digits == c.phone_digits
            ) or (cand.domain and cand.domain == c.domain):
                return c
        return None

    # ---------------- Step 3-4: research + verified email ----------------
    async def research(self, fetcher: Fetcher, todo: list[Candidate]) -> list[Candidate]:
        verified: list[Candidate] = []
        taken = set(self.history.emails)
        for c in self.pool:
            if c.chosen_email:
                taken.add(c.chosen_email.email)
        for i in range(0, len(todo), 10):
            if self.minutes() > self.s.total_budget_minutes:
                self.stats.notes.append("research stopped at the time budget")
                break
            batch = todo[i : i + 10]
            await research_sites(fetcher, batch)
            for c in batch:
                self.stats.researched += 1
                c.chosen_email = choose_email(c.emails, self.s.allow_freemail, taken)
                if c.chosen_email is None:
                    self.stats.dropped_no_email += 1
                    c.notes.append("no verified public email")
                    continue
                if not c.state:
                    self.stats.dropped_reasons["state could not be determined"] += 1
                    c.chosen_email = None
                    continue
                if self.history.seen(c):
                    self.stats.dropped_reasons["already delivered in an earlier week"] += 1
                    c.chosen_email = None
                    continue
                taken.add(c.chosen_email.email)
                verified.append(c)
            log.info("researched %d/%d, verified %d", min(i + 10, len(todo)), len(todo), len(verified))
        return verified

    # ---------------- selection with state spread ----------------
    def select(self, verified: list[Candidate]) -> tuple[list[Candidate], list[Candidate]]:
        ranked = sorted(verified, key=lambda c: (-c.pain_score, -len(c.complaints)))
        chosen: list[Candidate] = []
        reserve: list[Candidate] = []
        per_state: Counter = Counter()
        keys: set[str] = set()
        for c in ranked:
            ident = {c.name_key, c.domain, c.phone_digits, c.chosen_email.email}
            ident.discard("")
            if ident & keys:
                continue
            if len(chosen) < self.s.target_count and per_state[c.state] < self.s.max_per_state:
                chosen.append(c)
                per_state[c.state] += 1
                keys |= ident
            else:
                reserve.append(c)
        return chosen, reserve

    # ---------------- Step 6: spot-check ----------------
    async def spot_check(self, fetcher: Fetcher, rows: list[Candidate]) -> list[Candidate]:
        """Re-crawl source pages for 10 random rows. Returns rows that failed."""
        sample = random.Random(self.s.run_date).sample(rows, min(self.s.spot_check_count, len(rows)))
        urls = []
        for c in sample:
            urls.append(c.chosen_email.source_url)
            urls.append(c.complaints[0].review.url)
        pages = await fetcher.fetch_many(urls, fresh=True)
        failed = []
        for c in sample:
            ep = pages.get(canonical(c.chosen_email.source_url))
            rp = pages.get(canonical(c.complaints[0].review.url))
            problems = []
            if ep is None or not ep.ok:
                problems.append("email source page unreachable on re-crawl")
            elif c.chosen_email.email not in extract_emails(ep.html, ep.markdown):
                problems.append("email no longer on source page")
            if rp is None or not rp.ok:
                problems.append("review page unreachable on re-crawl")
            else:
                probe = " ".join(c.complaints[0].excerpt.strip("…").split()[:6]).lower()
                # Reviews may live in visible text or in JSON-LD, so search both.
                page_text = re.sub(
                    r"\s+", " ", " ".join([rp.markdown or "", _strip_tags(rp.html), html.unescape(rp.html)])
                ).lower()
                if probe and probe not in page_text:
                    problems.append("review excerpt not found on re-crawl")
            if problems:
                failed.append(c)
                self.stats.spot_check_failures.append(f"{c.agency_name}: {'; '.join(problems)}")
        return failed

    # ---------------- main ----------------
    async def run(self) -> dict:
        s = self.s
        searcher = Searcher(s.searxng_url)
        queries = build_queries(seed=s.run_date, limit=s.max_search_queries)
        verified: list[Candidate] = []
        researched_ids: set[int] = set()

        async with Fetcher() as fetcher:
            # Pool first (~120), then research; repeat while short and time remains.
            target_pool = s.pool_target
            while True:
                await self.discover(fetcher, searcher, queries, until=target_pool)
                todo = sorted(
                    (c for c in self.pool if id(c) not in researched_ids),
                    key=lambda c: -c.pain_score,
                )
                researched_ids |= {id(c) for c in todo}
                verified += await self.research(fetcher, todo)
                chosen, _ = self.select(verified)
                if (
                    len(chosen) >= s.target_count
                    or not queries
                    or self.minutes() > s.discovery_budget_minutes
                    or self.minutes() > s.total_budget_minutes
                ):
                    break
                target_pool = len(self.pool) + 40

            self.stats.pool = len(self.pool)
            self.stats.qualified = len(verified)
            chosen, reserve = self.select(verified)

            # Write emails + summaries, QA, spot-check, backfill failures.
            dropped: list[tuple[Candidate, list[str]]] = []
            for round_ in range(3):
                for c in chosen:
                    c.summary = research_summary(c)
                compose_all(chosen, s)
                bad = []
                for c in chosen:
                    problems = check_row(c, s)
                    if problems:
                        bad.append(c)
                        dropped.append((c, problems))
                if round_ == 0:  # Step 6 spot-check: 10 random rows, re-crawled
                    bad += [c for c in await self.spot_check(fetcher, [c for c in chosen if c not in bad])
                            if c not in bad]
                if not bad:
                    break
                chosen = [c for c in chosen if c not in bad]
                per_state = Counter(c.state for c in chosen)
                for r in list(reserve):
                    if len(chosen) >= s.target_count:
                        break
                    if per_state[r.state] < s.max_per_state:
                        chosen.append(r)
                        per_state[r.state] += 1
                        reserve.remove(r)
                chosen.sort(key=lambda c: (-c.pain_score, -len(c.complaints)))
            for c, problems in dropped:
                for p in problems:
                    self.stats.dropped_reasons[f"QA: {p}"] += 1

            report = check_list(chosen, s, self.history)
            blocked = {d: sorted(r) for d, r in fetcher.blocked.items()}
            fetch_count = fetcher.fetch_count

        return self._finish(chosen, report, blocked, fetch_count, searcher)

    # ---------------- Step 7: deliver ----------------
    def _finish(self, rows, report: QAReport, blocked, fetch_count, searcher) -> dict:
        s = self.s
        # A row that still fails QA is never delivered.
        bad_names = {ri.agency for ri in report.row_issues}
        rows = [c for c in rows if c.agency_name not in bad_names]
        s.output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = deliver.write_csv(rows, s.output_dir / f"prospects-{s.run_date}.csv")

        sheet_url, sheet_err = (None, "dry run: Google Sheet not created")
        table_lines = None
        if s.deliver and rows:
            sheet_url, sheet_err = deliver.create_sheet(rows, s)
        elif not rows:
            sheet_err = "no rows qualified, so no sheet was created"
        if s.delivery == "routine":
            # The routine session posts these files with the Slack connector.
            runs_csv = deliver.write_csv(rows, s.runs_dir / f"prospects-{s.run_date}.csv")
            (s.output_dir / f"canvas-{s.run_date}.md").write_text(
                deliver.canvas_markdown(rows, s), encoding="utf-8"
            )
            pending = s.output_dir / "pending-history.csv"
            pending.unlink(missing_ok=True)
            if rows:
                history_mod.append(pending, s.run_date, rows)
            table_lines = [
                f"*Prospect table (Slack canvas):* {deliver.CANVAS_PLACEHOLDER}",
                f"*CSV:* {deliver.csv_repo_url(runs_csv.name)}",
            ]

        summary = build_summary(
            s, rows, self.stats, report, sheet_url, sheet_err, blocked, fetch_count, searcher,
            table_lines=table_lines,
        )
        (s.output_dir / f"summary-{s.run_date}.md").write_text(summary, encoding="utf-8")
        if s.delivery == "routine":
            (s.output_dir / f"slack-summary-{s.run_date}.md").write_text(
                deliver.to_standard_markdown(summary), encoding="utf-8"
            )
        slack = deliver.SlackResult()
        if s.deliver:
            slack = deliver.post_summary(s, summary, csv_path if rows else None)
            if not slack.channel_link and not slack.dm_link:
                (s.output_dir / FAILURE_MARKER).unlink(missing_ok=True)
            else:
                (s.output_dir / FAILURE_MARKER).write_text("summary posted")

        # Record as delivered only once Slack has them, so a failed delivery
        # doesn't hide these agencies from future weeks.
        if rows and s.deliver and (slack.channel_link or slack.dm_link):
            history_mod.append(s.history_path, s.run_date, rows)

        result = {
            "run_date": s.run_date,
            "delivered": len(rows),
            "target": s.target_count,
            "sheet_url": sheet_url,
            "sheet_error": sheet_err,
            "slack_channel_link": slack.channel_link,
            "slack_dm_link": slack.dm_link,
            "slack_errors": slack.errors,
            "screened": self.stats.screened,
            "pool": self.stats.pool,
            "qualified": self.stats.qualified,
            "dropped_no_email": self.stats.dropped_no_email,
            "dropped_reasons": dict(self.stats.dropped_reasons),
            "qa_warnings": report.warnings,
            "qa_list_issues": report.list_issues,
            "spot_check_failures": self.stats.spot_check_failures,
            "blocked": blocked,
            "minutes": round(self.minutes(), 1),
        }
        (s.output_dir / f"run-{s.run_date}.json").write_text(json.dumps(result, indent=2, default=str))
        return result


# ---------------------------------------------------------------------------
def _subpages(url: str, platform: str) -> list[str]:
    if platform == "BBB":
        return bbb_reviews_url(url)[1:]
    if platform == "Trustpilot":
        return [url + "?stars=1&stars=2"]
    return []


def _merge(into: Candidate, other: Candidate) -> None:
    have = {r.text[:120] for r in into.reviews}
    into.reviews += [r for r in other.reviews if r.text[:120] not in have]
    known = {p.platform for p in into.platforms}
    into.platforms += [p for p in other.platforms if p.platform not in known]
    into.emails += other.emails
    for attr in ("agent_name", "city", "state", "website", "phone"):
        if not getattr(into, attr) and getattr(other, attr):
            setattr(into, attr, getattr(other, attr))
    if into.carrier in ("", "Not stated") and other.carrier:
        into.carrier = other.carrier


def _strip_tags(html: str) -> str:
    from bs4 import BeautifulSoup

    return BeautifulSoup(html or "", "lxml").get_text(" ")


def build_summary(
    s: Settings, rows, stats: Stats, report: QAReport, sheet_url, sheet_err, blocked, fetch_count, searcher,
    table_lines: Optional[list[str]] = None,
) -> str:
    out: list[str] = []
    if not s.company_address:
        out.append(
            ":warning: *COMPANY_ADDRESS is not set.* These emails cannot be sent until the "
            "mailing address variable is set (each footer ends with "
            f"`{ADDRESS_MISSING_LINE}`)."
        )
    out.append(f"*{deliver.sheet_title(s.run_date)}*")
    n = len(rows)
    if n < s.target_count:
        out.append(
            f":rotating_light: *Shortfall: {n} of {s.target_count} prospects delivered.* "
            + _shortfall_reason(s, stats, n)
        )
    else:
        out.append(f"*Total:* {n} new prospects (none sent before).")
    if table_lines:
        out.append("\n".join(table_lines))
    else:
        out.append(f"*Sheet:* {sheet_url}" if sheet_url else f"*Sheet:* not created — {sheet_err}")

    if rows:
        states = Counter(c.state for c in rows)
        out.append(
            f"*States covered ({len(states)}):* "
            + ", ".join(f"{st} ({k})" for st, k in sorted(states.items(), key=lambda x: (-x[1], x[0])))
        )
        cats = Counter(cat for c in rows for cat in c.issue_categories)
        out.append(
            "*Top issue categories:* "
            + "; ".join(f"{cat} ({k})" for cat, k in cats.most_common(5))
        )
        avg = sum(c.pain_score for c in rows) / n
        out.append(f"*Average Pain Score:* {avg:.1f}")
        top = sorted(rows, key=lambda c: -c.pain_score)[:3]
        out.append(
            "*Highest-pain agents:*\n"
            + "\n".join(
                f"{i}. {c.agency_name} ({c.city}, {c.state}) — {c.pain_score} — "
                f"{len(c.complaints)} complaints, mainly {(c.issue_categories or ['n/a'])[0]}"
                for i, c in enumerate(top, 1)
            )
        )
        out.append(f"*Metro / smaller-town mix:* {report.metro_count} big-metro, {report.small_town_count} smaller-town")

    out.append(
        "*Funnel:* "
        f"{stats.queries} searches → {stats.review_pages_found} review pages → "
        f"{stats.screened} agencies screened → {stats.pool} met the review criteria → "
        f"{stats.qualified} with a verified email → {n} delivered. "
        f"Dropped for no verified email: {stats.dropped_no_email}."
    )
    if stats.dropped_reasons:
        out.append(
            "*Other drops:* "
            + "; ".join(f"{r} ({k})" for r, k in stats.dropped_reasons.most_common(8))
        )

    blocked_lines = [f"{d}: {', '.join(r)}" for d, r in sorted(blocked.items())][:15]
    thin_platforms = [p for p in ("BBB", "Trustpilot", "Allstate agent page", "State Farm agent page",
                                  "Farmers agent page") if stats.platform_hits[p] == 0]
    thin_states = sorted(
        st for st in US_STATES if st != "DC" and stats.state_pool.get(st, 0) == 0
    )
    src = ["*Blocked or thin sources:*"]
    src.append("• Not crawled by design: " + "; ".join(f"{k} ({v})" for k, v in NOT_CRAWLED_PLATFORMS.items()))
    if blocked_lines:
        src.append("• Blocked during this run: " + "; ".join(blocked_lines))
    if thin_platforms:
        src.append("• No search results this week from: " + ", ".join(thin_platforms))
    if searcher.errors:
        src.append("• Search errors: " + ", ".join(f"{k} ×{v}" for k, v in searcher.errors.items()))
    if thin_states:
        src.append(f"• States with no qualifying candidates ({len(thin_states)}): " + ", ".join(thin_states))
    out.append("\n".join(src))

    qa = []
    if report.warnings:
        qa += [f"• {w}" for w in report.warnings]
    if report.list_issues:
        qa += [f"• {w}" for w in report.list_issues]
    if stats.spot_check_failures:
        qa.append(
            f"• Spot-check: {len(stats.spot_check_failures)} rows failed re-crawl and were replaced: "
            + "; ".join(stats.spot_check_failures[:5])
        )
    else:
        qa.append(f"• Spot-check: {min(s.spot_check_count, n)} random rows re-crawled, all matched.")
    out.append("*Quality check:*\n" + "\n".join(qa))
    if stats.notes:
        out.append("*Notes:* " + "; ".join(dict.fromkeys(stats.notes)))
    out.append(
        f"_Pages fetched: {fetch_count}. No emails were sent to any agent; "
        "outreach waits for your approval._"
    )
    return "\n\n".join(out)


def _shortfall_reason(s: Settings, stats: Stats, n: int) -> str:
    bits = []
    if stats.pool < s.target_count:
        bits.append(
            f"only {stats.pool} agencies had 2+ dated call complaints in the last 18 months "
            "on pages we are allowed to crawl"
        )
    if stats.dropped_no_email:
        bits.append(f"{stats.dropped_no_email} were dropped for having no verified public email")
    if stats.qualified >= s.target_count and n < s.target_count:
        bits.append(f"the {s.max_per_state}-per-state cap and QA left {n}")
    if stats.notes:
        bits.append("; ".join(dict.fromkeys(stats.notes)))
    return ("Why: " + "; ".join(bits) + ".") if bits else ""


# ---------------------------------------------------------------------------
def record_history(settings: Settings) -> int:
    """Routine step after Slack posting succeeded: move pending rows into
    prospects/history.csv so they are never sent again."""
    pending = settings.output_dir / "pending-history.csv"
    if not pending.exists():
        print("no pending-history.csv: nothing to record")
        return 0
    import csv as _csv

    with pending.open(newline="", encoding="utf-8") as f:
        rows = list(_csv.DictReader(f))
    new_file = not settings.history_path.exists() or settings.history_path.stat().st_size == 0
    settings.history_path.parent.mkdir(parents=True, exist_ok=True)
    with settings.history_path.open("a", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [])
        if new_file and rows:
            w.writeheader()
        w.writerows(rows)
    pending.unlink()
    print(f"recorded {len(rows)} prospects in {settings.history_path}")
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "record-history":
        return record_history(Settings.from_env())
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout
    )
    for noisy in ("httpx", "crawl4ai", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    settings = Settings.from_env()
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = asyncio.run(Pipeline(settings).run())
    except Exception as exc:
        tb = traceback.format_exc()
        log.error("pipeline failed:\n%s", tb)
        (settings.output_dir / "failure.txt").write_text(
            f"{type(exc).__name__}: {str(exc)[:500]}\n\n{tb[-3000:]}", encoding="utf-8"
        )
        if settings.deliver:
            errs = deliver.post_alert(
                settings,
                f":x: *Insurance prospecting run failed ({settings.run_date}).* "
                f"No prospects were delivered this week.\nReason: `{type(exc).__name__}: {str(exc)[:500]}`\n"
                "See the GitHub Actions run log for the full traceback.",
            )
            if not errs:
                (settings.output_dir / FAILURE_MARKER).write_text("failure posted")
        return 1
    print(json.dumps(result, indent=2, default=str))
    # Slack summary is the alert for a shortfall. If Slack itself failed,
    # fail the job so the workflow's fallback alert step runs.
    if settings.deliver and not (result["slack_channel_link"] or result["slack_dm_link"]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
