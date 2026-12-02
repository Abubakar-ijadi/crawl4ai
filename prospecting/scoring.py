"""Pain Score (1-10): frequency, recency, severity and rating impact."""

from __future__ import annotations

from datetime import date

from .models import Candidate


def pain_score(c: Candidate, today: date) -> float:
    comps = c.complaints
    if not comps:
        return 1.0

    # Frequency: 0-3 points. 2 complaints = 1.5, 4 = 2.5, 6+ = 3.
    n = len(comps)
    freq = min(3.0, 0.5 + 0.5 * n)

    # Recency: 0-2.5 points from the newest complaint.
    newest = max(x.review.date for x in comps)
    age = (today - newest).days
    if age <= 90:
        rec = 2.5
    elif age <= 180:
        rec = 2.0
    elif age <= 365:
        rec = 1.25
    else:
        rec = 0.5

    # Severity: 0-2.5 points. Lost customers / switched carriers weigh most,
    # then the breadth of issue categories.
    severe = sum(1 for x in comps if x.severe)
    cats = len(c.issue_categories)
    sev = min(2.5, 1.0 * min(severe, 2) + 0.25 * max(0, cats - 1))

    # Rating impact: 0-2 points. Low average and 1-star complaint reviews.
    rating = c.rating
    if rating is None:
        rimp = 0.75
    elif rating < 2.5:
        rimp = 2.0
    elif rating < 3.5:
        rimp = 1.5
    elif rating < 4.2:
        rimp = 1.0
    else:
        rimp = 0.5
    ones = sum(1 for x in comps if x.review.rating is not None and x.review.rating <= 1.5)
    if ones and rimp < 2.0:
        rimp = min(2.0, rimp + 0.25 * ones)

    score = freq + rec + sev + rimp
    return round(max(1.0, min(10.0, score)), 1)
