"""Step 7 delivery: CSV, Google Sheet (gspread) and Slack (slack_sdk)."""

from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import SHEET_COLUMNS, Settings
from .models import Candidate

log = logging.getLogger(__name__)


def sheet_title(run_date: str) -> str:
    return f"Insurance Agent Prospects — Missed Calls — {run_date}"


def evidence_cell(c: Candidate) -> str:
    lines = []
    for comp in c.complaints[:2]:
        lines.append(
            f"“{comp.excerpt}” — {comp.review.url} ({comp.review.date.isoformat()})"
        )
    return "\n".join(lines)


def to_rows(cands: list[Candidate]) -> list[list]:
    rows = []
    for i, c in enumerate(cands, 1):
        e = c.chosen_email
        rows.append(
            [
                i,
                c.agent_name,
                c.agency_name,
                c.carrier,
                c.city,
                c.state,
                c.website,
                c.phone,
                e.email if e else "",
                e.source_url if e else "",
                e.confidence if e else "",
                ", ".join(dict.fromkeys(p.platform for p in c.platforms)),
                c.rating if c.rating is not None else "n/a",
                c.review_count if c.review_count is not None else "n/a",
                len(c.complaints),
                "; ".join(c.issue_categories),
                evidence_cell(c),
                c.summary,
                c.pain_score,
                c.subject,
                c.body,
            ]
        )
    return rows


def write_csv(cands: list[Candidate], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(SHEET_COLUMNS)
        w.writerows(to_rows(cands))
    return path


# ---------------------------------------------------------------------------
# Google Sheets
# ---------------------------------------------------------------------------
def create_sheet(cands: list[Candidate], settings: Settings) -> tuple[Optional[str], str]:
    """Returns (url, error). Never raises."""
    if not settings.google_service_account_json:
        return None, "GOOGLE_SERVICE_ACCOUNT_JSON is not set"
    try:
        import gspread
        from google.oauth2.service_account import Credentials

        info = json.loads(settings.google_service_account_json)
        creds = Credentials.from_service_account_info(
            info,
            scopes=[
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive",
            ],
        )
        gc = gspread.authorize(creds)
        sh = gc.create(sheet_title(settings.run_date), folder_id=settings.google_drive_folder_id or None)
        ws = sh.sheet1
        ws.update_title("Prospects")
        rows = to_rows(cands)
        n = len(rows)
        ws.resize(rows=max(n + 1, 2), cols=len(SHEET_COLUMNS))
        ws.update([SHEET_COLUMNS] + rows, "A1", value_input_option="RAW")
        ws.freeze(rows=1)
        last_col = _col_letter(len(SHEET_COLUMNS))
        ws.format(f"A1:{last_col}1", {"textFormat": {"bold": True}})
        if n:
            ws.sort((SHEET_COLUMNS.index("Pain Score") + 1, "des"), range=f"A2:{last_col}{n + 1}")
            body_col = _col_letter(SHEET_COLUMNS.index("Email Body") + 1)
            ev_col = _col_letter(SHEET_COLUMNS.index("Evidence (excerpt + URL + date)") + 1)
            sum_col = _col_letter(SHEET_COLUMNS.index("Research Summary") + 1)
            wrap = {"wrapStrategy": "WRAP", "verticalAlignment": "TOP"}
            ws.format(f"{body_col}2:{body_col}{n + 1}", wrap)
            ws.format(f"{ev_col}2:{ev_col}{n + 1}", wrap)
            ws.format(f"{sum_col}2:{sum_col}{n + 1}", wrap)
            sh.batch_update(
                {
                    "requests": [
                        _width(ws.id, SHEET_COLUMNS.index("Email Body"), 520),
                        _width(ws.id, SHEET_COLUMNS.index("Evidence (excerpt + URL + date)"), 420),
                        _width(ws.id, SHEET_COLUMNS.index("Research Summary"), 380),
                    ]
                }
            )
        for email in settings.google_share_emails:
            sh.share(email, perm_type="user", role="writer", notify=False)
        return sh.url, ""
    except Exception as exc:  # report, don't crash: the CSV still goes out
        msg = str(exc)
        if "storageQuotaExceeded" in msg or "storage quota" in msg.lower():
            msg += (
                " (service accounts have no Drive storage of their own: set "
                "GOOGLE_DRIVE_FOLDER_ID to a Shared Drive folder the service account can edit)"
            )
        log.exception("Google Sheet creation failed")
        return None, f"Google Sheet creation failed: {msg[:400]}"


def _col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _width(sheet_id: int, col_index: int, px: int) -> dict:
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "COLUMNS",
                "startIndex": col_index,
                "endIndex": col_index + 1,
            },
            "properties": {"pixelSize": px},
            "fields": "pixelSize",
        }
    }


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------
@dataclass
class SlackResult:
    channel_link: str = ""
    dm_link: str = ""
    errors: list[str] = field(default_factory=list)


def _client(settings: Settings):
    from slack_sdk import WebClient

    return WebClient(token=settings.slack_bot_token)


def _post(client, channel: str, text: str, csv_path: Optional[Path], title: str) -> tuple[str, str, str]:
    """Post text (+ CSV). Returns (channel_id, ts, permalink)."""
    resp = client.chat_postMessage(channel=channel, text=text, unfurl_links=False, unfurl_media=False)
    ch, ts = resp["channel"], resp["ts"]
    if csv_path and csv_path.exists():
        client.files_upload_v2(
            channel=ch,
            file=str(csv_path),
            filename=csv_path.name,
            title=title,
            initial_comment="CSV export of this week's prospects.",
        )
    link = client.chat_getPermalink(channel=ch, message_ts=ts)["permalink"]
    return ch, ts, link


def post_summary(settings: Settings, text: str, csv_path: Optional[Path]) -> SlackResult:
    res = SlackResult()
    if not settings.slack_bot_token:
        res.errors.append("SLACK_BOT_TOKEN is not set")
        return res
    client = _client(settings)
    title = sheet_title(settings.run_date)
    posted: list[tuple[str, str]] = []
    for label, target in (("channel", settings.slack_channel_id), ("DM", settings.slack_user_id)):
        if not target:
            res.errors.append(f"Slack {label} target not set")
            continue
        try:
            ch, ts, link = _post(client, target, text, csv_path, title)
            posted.append((ch, ts))
            if label == "channel":
                res.channel_link = link
            else:
                res.dm_link = link
        except Exception as exc:
            res.errors.append(f"Slack {label} post failed: {_slack_err(exc)}")
    # Add delivery confirmation (with message links) to both posts.
    confirm = "\n\n*Delivery*\n" + "\n".join(
        [
            f"• Channel post: {res.channel_link or 'FAILED'}",
            f"• DM: {res.dm_link or 'FAILED'}",
        ]
        + [f"• {e}" for e in res.errors]
    )
    for ch, ts in posted:
        try:
            client.chat_update(channel=ch, ts=ts, text=text + confirm)
        except Exception as exc:
            res.errors.append(f"Slack update failed: {_slack_err(exc)}")
    return res


def post_alert(settings: Settings, text: str) -> list[str]:
    """Best-effort failure/shortfall alert to the channel and the DM."""
    errors = []
    if not settings.slack_bot_token:
        return ["SLACK_BOT_TOKEN is not set"]
    client = _client(settings)
    for target in (settings.slack_channel_id, settings.slack_user_id):
        if not target:
            continue
        try:
            client.chat_postMessage(channel=target, text=text, unfurl_links=False)
        except Exception as exc:
            errors.append(_slack_err(exc))
    return errors


def _slack_err(exc: Exception) -> str:
    resp = getattr(exc, "response", None)
    if resp is not None:
        try:
            return str(resp.get("error") or exc)
        except Exception:
            pass
    return str(exc)[:200]


# ---------------------------------------------------------------------------
# Routine delivery: files the Claude routine posts with the Slack connector
# ---------------------------------------------------------------------------
CANVAS_PLACEHOLDER = "CANVAS_URL"
REPO_WEB = "https://github.com/Abubakar-ijadi/crawl4ai"


def csv_repo_url(filename: str) -> str:
    import os

    branch = os.environ.get("PROSPECT_GIT_BRANCH", "claude/wonderful-bohr-0gncmj")
    return f"{REPO_WEB}/blob/{branch}/prospects/runs/{filename}"


def to_standard_markdown(slack_mrkdwn: str) -> str:
    """Slack mrkdwn (*bold*) -> standard markdown (**bold**) for the connector."""
    import re

    return re.sub(r"(?<![*\w])\*([^*\n]+?)\*(?![*\w])", r"**\1**", slack_mrkdwn)


def _cell(text) -> str:
    return str(text if text not in (None, "") else "n/a").replace("\n", " ").strip()


def canvas_markdown(cands: list[Candidate], settings: Settings) -> str:
    """One section per prospect, ranked by Pain Score: the review copy of the
    Sheet, readable in Slack. Follows Slack canvas markdown rules (no code or
    headings inside lists)."""
    out = [
        f"Ranked by Pain Score. Run date {settings.run_date}. "
        f"{len(cands)} prospects. **No emails have been sent.**",
        "",
    ]
    if not settings.company_address:
        out += [
            "::: {.callout}",
            "COMPANY_ADDRESS is not set, so every footer ends with "
            "[MAILING ADDRESS REQUIRED BEFORE SENDING]. These emails cannot be sent yet.",
            ":::",
            "",
        ]
    for i, c in enumerate(cands, 1):
        e = c.chosen_email
        platforms = ", ".join(
            f"{p.platform} {p.rating if p.rating is not None else 'n/a'}★ ({p.review_count if p.review_count is not None else 'n/a'} reviews)"
            for p in c.platforms
        )
        out += [
            "---",
            f"## {i}. {_cell(c.agency_name)} (Pain {c.pain_score})",
            "",
            f"- **Agent:** {_cell(c.agent_name)} · **Carrier:** {_cell(c.carrier)} · **Location:** {_cell(c.city)}, {_cell(c.state)}",
            f"- **Website:** {_cell(c.website)} · **Phone:** {_cell(c.phone)}",
            f"- **Email:** {e.email if e else 'n/a'} ({e.confidence if e else 'n/a'}) · [email source]({e.source_url if e else ''})",
            f"- **Reviews:** {platforms} · **Call complaints:** {len(c.complaints)} · **Issues:** {'; '.join(c.issue_categories)}",
        ]
        for comp in c.complaints[:2]:
            out.append(
                f"- **Evidence:** “{_cell(comp.excerpt)}” · [{comp.review.platform}, {comp.review.date.isoformat()}]({comp.review.url})"
            )
        out += [f"- **Research:** {_cell(c.summary)}", "", f"**Subject:** {c.subject}", ""]
        out += ["> " + line if line else ">" for line in c.body.split("\n")]
        out.append("")
    return "\n".join(out)
