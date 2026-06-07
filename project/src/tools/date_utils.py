"""Natural language date parsing for facility management queries.

LESSONS FROM PRODUCTION:
- Error 13: LLM was date-blind -- always provide get_current_datetime tool
- Error 21: "Show me January data" failed -- date parser must handle month names
"""

from __future__ import annotations

import calendar
import logging
import re
from datetime import date, datetime, timedelta
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Month name / abbreviation mapping
# ---------------------------------------------------------------------------

_MONTH_MAP = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_DAY_NAME_MAP = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

# ---------------------------------------------------------------------------
# Core date parsing
# ---------------------------------------------------------------------------

def _iso_date(text: str) -> Optional[Dict[str, str]]:
    """Try to parse YYYY-MM-DD or YYYY-MM."""
    # Full ISO date
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt = date(y, mo, d)
        iso = dt.isoformat()
        return {"start_date": iso, "end_date": iso, "parsed_phrase": f"date {iso}"}

    # Year-month only
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", text)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        _, last_day = calendar.monthrange(y, mo)
        return {
            "start_date": f"{y:04d}-{mo:02d}-01",
            "end_date": f"{y:04d}-{mo:02d}-{last_day:02d}",
            "parsed_phrase": f"month {y}-{mo:02d}",
        }
    return None


def _month_name(text: str, reference: date) -> Optional[Dict[str, str]]:
    """Handle 'January', 'February', etc."""
    month_num = _MONTH_MAP.get(text)
    if month_num is None:
        return None

    # Determine year: if the month has already passed this year, use last year
    if month_num > reference.month:
        year = reference.year - 1
    else:
        year = reference.year

    _, last_day = calendar.monthrange(year, month_num)
    start = f"{year:04d}-{month_num:02d}-01"
    end = f"{year:04d}-{month_num:02d}-{last_day:02d}"
    month_name = calendar.month_name[month_num]
    return {
        "start_date": start,
        "end_date": end,
        "parsed_phrase": f"{month_name} {year}",
    }


def _relative_phrases(text: str, reference: date) -> Optional[Dict[str, str]]:
    """Handle 'this month', 'last month', 'this week', etc."""

    # today
    if text in ("today", "now"):
        iso = reference.isoformat()
        return {"start_date": iso, "end_date": iso, "parsed_phrase": "today"}

    # yesterday
    if text == "yesterday":
        d = reference - timedelta(days=1)
        iso = d.isoformat()
        return {"start_date": iso, "end_date": iso, "parsed_phrase": "yesterday"}

    # tomorrow
    if text == "tomorrow":
        d = reference + timedelta(days=1)
        iso = d.isoformat()
        return {"start_date": iso, "end_date": iso, "parsed_phrase": "tomorrow"}

    # this month
    if text in ("this month", "current month"):
        _, last_day = calendar.monthrange(reference.year, reference.month)
        return {
            "start_date": f"{reference.year:04d}-{reference.month:02d}-01",
            "end_date": f"{reference.year:04d}-{reference.month:02d}-{last_day:02d}",
            "parsed_phrase": f"{calendar.month_name[reference.month]} {reference.year}",
        }

    # last month
    if text in ("last month", "previous month"):
        if reference.month == 1:
            y, m = reference.year - 1, 12
        else:
            y, m = reference.year, reference.month - 1
        _, last_day = calendar.monthrange(y, m)
        return {
            "start_date": f"{y:04d}-{m:02d}-01",
            "end_date": f"{y:04d}-{m:02d}-{last_day:02d}",
            "parsed_phrase": f"{calendar.month_name[m]} {y}",
        }

    # this week (Mon-Sun)
    if text in ("this week", "current week"):
        monday = reference - timedelta(days=reference.weekday())
        sunday = monday + timedelta(days=6)
        return {
            "start_date": monday.isoformat(),
            "end_date": sunday.isoformat(),
            "parsed_phrase": f"week of {monday.isoformat()}",
        }

    # last week
    if text in ("last week", "previous week"):
        monday = reference - timedelta(days=reference.weekday() + 7)
        sunday = monday + timedelta(days=6)
        return {
            "start_date": monday.isoformat(),
            "end_date": sunday.isoformat(),
            "parsed_phrase": f"week of {monday.isoformat()}",
        }

    # last N days / past N days
    m = re.match(r"(?:last|past)\s+(\d+)\s+days?", text)
    if m:
        n = int(m.group(1))
        start = reference - timedelta(days=n - 1)
        return {
            "start_date": start.isoformat(),
            "end_date": reference.isoformat(),
            "parsed_phrase": f"last {n} days",
        }

    # last N weeks
    m = re.match(r"(?:last|past)\s+(\d+)\s+weeks?", text)
    if m:
        n = int(m.group(1))
        start = reference - timedelta(weeks=n)
        return {
            "start_date": start.isoformat(),
            "end_date": reference.isoformat(),
            "parsed_phrase": f"last {n} weeks",
        }

    # last N months
    m = re.match(r"(?:last|past)\s+(\d+)\s+months?", text)
    if m:
        n = int(m.group(1))
        total_months = reference.year * 12 + reference.month - n
        y = total_months // 12
        mth = total_months % 12 or 12
        if mth == 0:
            mth = 12
            y -= 1
        _, last_day = calendar.monthrange(y, mth)
        start = f"{y:04d}-{mth:02d}-01"
        end = f"{reference.year:04d}-{reference.month:02d}-{reference.day:02d}"
        return {
            "start_date": start,
            "end_date": end,
            "parsed_phrase": f"last {n} months",
        }

    # this year
    if text in ("this year", "current year"):
        return {
            "start_date": f"{reference.year:04d}-01-01",
            "end_date": f"{reference.year:04d}-12-31",
            "parsed_phrase": f"year {reference.year}",
        }

    # last year
    if text in ("last year", "previous year"):
        y = reference.year - 1
        return {
            "start_date": f"{y:04d}-01-01",
            "end_date": f"{y:04d}-12-31",
            "parsed_phrase": f"year {y}",
        }

    # Q1, Q2, Q3, Q4
    m = re.match(r"q([1-4])\s*(\d{4})?", text)
    if m:
        q = int(m.group(1))
        year = int(m.group(2)) if m.group(2) else reference.year
        start_month = (q - 1) * 3 + 1
        end_month = start_month + 2
        _, last_day = calendar.monthrange(year, end_month)
        return {
            "start_date": f"{year:04d}-{start_month:02d}-01",
            "end_date": f"{year:04d}-{end_month:02d}-{last_day:02d}",
            "parsed_phrase": f"Q{q} {year}",
        }

    return None


def _year_only(text: str, reference: date) -> Optional[Dict[str, str]]:
    """Handle bare year like '2024'."""
    m = re.fullmatch(r"(\d{4})", text)
    if m:
        year = int(m.group(1))
        return {
            "start_date": f"{year:04d}-01-01",
            "end_date": f"{year:04d}-12-31",
            "parsed_phrase": f"year {year}",
        }
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_natural_date(text: str, reference: datetime = None) -> Optional[Dict[str, str]]:
    """Parse natural language date expressions into SQL-friendly date range.

    Handles:
        - "January", "February", etc. -> full month range
        - "this month" -> current month range
        - "last month" -> previous month range
        - "this week" -> current week (Mon-Sun)
        - "last N days" -> last N days from reference
        - "yesterday" -> yesterday
        - "today" -> today
        - ISO dates (YYYY-MM-DD) -> single day
        - "YYYY-MM" -> month range
        - "Q1 2024" -> quarter range
        - "2024" -> full year

    Returns:
        {"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", "parsed_phrase": "..."}
        or None if parsing fails.
    """
    if not text or not text.strip():
        return None

    if reference is None:
        reference = datetime.now()
    ref_date = reference.date() if isinstance(reference, datetime) else reference

    # Normalize input
    normalized = text.strip().lower()
    # Remove extra whitespace
    normalized = re.sub(r"\s+", " ", normalized)

    # Try each parser in order of specificity
    for parser in (_iso_date, _month_name, _relative_phrases, _year_only):
        result = parser(normalized, ref_date)
        if result is not None:
            logger.debug("parse_natural_date(%r) -> %s", text, result)
            return result

    logger.warning("parse_natural_date failed for text: %r", text)
    return None


def get_current_datetime() -> Dict[str, str]:
    """Return current datetime info for LLM context.

    LESSON: Error 13 -- LLM was date-blind without this.

    Returns:
        {
            "current_date": "YYYY-MM-DD",
            "current_time": "HH:MM:SS",
            "current_day": "Monday",
            "current_month": "January",
            "current_year": 2026,
            "iso": "2026-06-07T...",
        }
    """
    now = datetime.now()
    return {
        "current_date": now.strftime("%Y-%m-%d"),
        "current_time": now.strftime("%H:%M:%S"),
        "current_day": now.strftime("%A"),
        "current_month": now.strftime("%B"),
        "current_year": str(now.year),
        "iso": now.isoformat(),
    }


def format_date_range(start: str, end: str) -> str:
    """Format a date range for human-readable display."""
    if start == end:
        return start
    return f"{start} to {end}"


def add_days(date_str: str, days: int) -> str:
    """Add days to an ISO date string, return new ISO date string."""
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    return (d + timedelta(days=days)).isoformat()


def days_between(start: str, end: str) -> int:
    """Return number of days between two ISO date strings."""
    d1 = datetime.strptime(start, "%Y-%m-%d").date()
    d2 = datetime.strptime(end, "%Y-%m-%d").date()
    return (d2 - d1).days
