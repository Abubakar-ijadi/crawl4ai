"""prospects/history.csv: every agent ever delivered, so weeks never repeat."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from .config import HISTORY_COLUMNS
from .models import Candidate, normalize_name, normalize_phone, registrable_domain


@dataclass
class History:
    names: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)
    domains: set[str] = field(default_factory=set)
    emails: set[str] = field(default_factory=set)
    rows: int = 0

    @classmethod
    def load(cls, path: Path) -> "History":
        h = cls()
        if not path.exists():
            return h
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                h.rows += 1
                h._add(
                    row.get("agency_name", ""),
                    row.get("phone", ""),
                    row.get("domain", ""),
                    row.get("email", ""),
                )
        return h

    def _add(self, name: str, phone: str, domain: str, email: str) -> None:
        if normalize_name(name):
            self.names.add(normalize_name(name))
        if normalize_phone(phone):
            self.phones.add(normalize_phone(phone))
        d = (domain or "").strip().lower()
        if d:
            self.domains.add(d)
        if email:
            self.emails.add(email.strip().lower())

    def add(self, c: Candidate) -> None:
        self._add(c.agency_name, c.phone, c.domain, c.chosen_email.email if c.chosen_email else "")

    def seen(self, c: Candidate) -> bool:
        if c.name_key and c.name_key in self.names:
            return True
        if c.phone_digits and c.phone_digits in self.phones:
            return True
        if c.domain and c.domain in self.domains:
            return True
        if c.chosen_email and c.chosen_email.email.lower() in self.emails:
            return True
        return False


def append(path: Path, run_date: str, cands: list[Candidate]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_COLUMNS)
        if new_file:
            w.writeheader()
        for c in cands:
            w.writerow(
                {
                    "run_date": run_date,
                    "agency_name": c.agency_name,
                    "agent_name": c.agent_name,
                    "phone": c.phone,
                    "domain": registrable_domain(c.website),
                    "email": c.chosen_email.email if c.chosen_email else "",
                    "city": c.city,
                    "state": c.state,
                }
            )
