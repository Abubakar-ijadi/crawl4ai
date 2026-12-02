"""Run settings, brand copy and constants.

Secrets and per-environment values come from environment variables, which the
GitHub Actions workflow fills from repository secrets and variables. Nothing
secret is hard-coded here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")

REPO_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Brand / offer (from the Ijadi brief). Used by compose.py.
# ---------------------------------------------------------------------------
COMPANY_NAME = "Ijadi"
COMPANY_WEBSITE = "https://ijadi.io"
COMPANY_DOMAIN_LABEL = "ijadi.io"
BOOKING_LINK = "https://ijadi.io/contact-sales/"
REPLY_TO = "success@ijadi.io"
DEMO_PHONE = "+1 (361) 320-3648"

DEFAULT_SENDER_NAME = "The Ijadi Team"
DEFAULT_SENDER_TITLE = "Customer Success"
ADDRESS_MISSING_LINE = "[MAILING ADDRESS REQUIRED BEFORE SENDING]"
OPT_OUT_LINE = "Reply 'no thanks' and I won't follow up."

# Issue categories (Step 2). Order matters for display only.
ISSUE_CATEGORIES = [
    "missed calls",
    "phone not answered",
    "voicemail full or not returned",
    "no callback / slow callback",
    "long hold",
    "hard to reach after hours",
    "no follow-up on quote or claim",
]

# Sheet columns, in the order Step 7 requires.
SHEET_COLUMNS = [
    "#",
    "Agent Name",
    "Agency Name",
    "Carrier",
    "City",
    "State",
    "Website",
    "Phone",
    "Email",
    "Email Source URL",
    "Email Confidence",
    "Review Platforms",
    "Rating",
    "Review Count",
    "Call Complaints (#)",
    "Issue Categories",
    "Evidence (excerpt + URL + date)",
    "Research Summary",
    "Pain Score",
    "Email Subject",
    "Email Body",
]

HISTORY_COLUMNS = [
    "run_date",
    "agency_name",
    "agent_name",
    "phone",
    "domain",
    "email",
    "city",
    "state",
]

# Polite crawling.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
PER_DOMAIN_DELAY = (2.0, 3.0)  # seconds between requests to the same domain
SEARCH_DELAY = (2.5, 4.0)  # seconds between search-engine queries


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value.strip() if value and value.strip() else default


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name, "")
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # Targets (Step 1/2)
    target_count: int = 50
    pool_target: int = 120
    max_per_state: int = 5
    min_states: int = 15
    min_call_complaints: int = 2
    lookback_days: int = 548  # 18 months
    spot_check_count: int = 10

    # Budget: stop discovery early enough to research, write and deliver
    # inside the workflow's 6-hour timeout.
    discovery_budget_minutes: int = 100
    total_budget_minutes: int = 170
    max_search_queries: int = 400

    # Sender (Run Settings)
    sender_name: str = DEFAULT_SENDER_NAME
    sender_title: str = DEFAULT_SENDER_TITLE
    company_address: str = ""

    # Delivery
    slack_bot_token: str = ""
    slack_channel_id: str = ""
    slack_user_id: str = ""
    google_service_account_json: str = ""
    google_drive_folder_id: str = ""
    google_share_emails: list[str] = field(default_factory=list)

    # Discovery
    searxng_url: str = ""
    allow_freemail: bool = False

    # Paths / run
    history_path: Path = REPO_ROOT / "prospects" / "history.csv"
    output_dir: Path = REPO_ROOT / "prospects" / "output"
    run_date: str = ""
    # "routine": write the Slack summary, canvas and CSV to files; the Claude
    #            routine posts them with the Slack connector (default).
    # "api":     post with SLACK_BOT_TOKEN / create the Google Sheet directly.
    # "none":    dry run, files only, history untouched.
    delivery: str = "routine"
    runs_dir: Path = REPO_ROOT / "prospects" / "runs"

    @property
    def deliver(self) -> bool:
        """True when this process itself posts to Slack / Google."""
        return self.delivery == "api"

    @classmethod
    def from_env(cls) -> "Settings":
        s = cls()
        s.target_count = _env_int("PROSPECT_TARGET_COUNT", s.target_count)
        s.pool_target = _env_int("PROSPECT_POOL_TARGET", s.pool_target)
        s.discovery_budget_minutes = _env_int(
            "PROSPECT_DISCOVERY_MINUTES", s.discovery_budget_minutes
        )
        s.total_budget_minutes = _env_int("PROSPECT_TOTAL_MINUTES", s.total_budget_minutes)
        s.max_search_queries = _env_int("PROSPECT_MAX_QUERIES", s.max_search_queries)

        s.sender_name = _env("SENDER_NAME", DEFAULT_SENDER_NAME)
        s.sender_title = _env("SENDER_TITLE", DEFAULT_SENDER_TITLE)
        s.company_address = _env("COMPANY_ADDRESS", "")

        s.slack_bot_token = _env("SLACK_BOT_TOKEN")
        s.slack_channel_id = _env("SLACK_CHANNEL_ID")
        s.slack_user_id = _env("SLACK_USER_ID")
        s.google_service_account_json = _env("GOOGLE_SERVICE_ACCOUNT_JSON")
        s.google_drive_folder_id = _env("GOOGLE_DRIVE_FOLDER_ID")
        s.google_share_emails = [
            e.strip() for e in _env("GOOGLE_SHARE_EMAILS").split(",") if e.strip()
        ]

        s.searxng_url = _env("SEARXNG_URL")
        s.allow_freemail = _env_bool("PROSPECT_ALLOW_FREEMAIL", False)
        s.delivery = _env("PROSPECT_DELIVERY", "routine").lower()
        if s.delivery not in ("routine", "api", "none"):
            s.delivery = "routine"
        if _env_bool("PROSPECT_DRY_RUN", False):
            s.delivery = "none"

        if _env("PROSPECT_HISTORY_PATH"):
            s.history_path = Path(_env("PROSPECT_HISTORY_PATH"))
        if _env("PROSPECT_OUTPUT_DIR"):
            s.output_dir = Path(_env("PROSPECT_OUTPUT_DIR"))
        s.run_date = _env("PROSPECT_RUN_DATE", run_date_today())
        return s


def run_date_today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def today_ny() -> datetime:
    return datetime.now(TZ)
