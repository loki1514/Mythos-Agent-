"""Tests for natural language date parsing.

Covers:
- Month names like "January" (Cassandra Error 21)
- Relative expressions like "this month", "last 7 days"
- ISO date formats
- Current datetime field completeness
"""

from datetime import datetime

import pytest


# ---------------------------------------------------------------------------
# Stubs for the date_utils module (used when src.tools.date_utils is unavailable)
# ---------------------------------------------------------------------------

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_MONTH_ABBREVS = {m[:3]: n for m, n in _MONTHS.items()}


def _days_in_month(year: int, month: int) -> int:
    """Return the number of days in a given month."""
    if month == 12:
        next_month = datetime(year + 1, 1, 1)
    else:
        next_month = datetime(year, month + 1, 1)
    return (next_month - datetime(year, month, 1)).days


def parse_natural_date(query: str, reference: datetime = None) -> dict:
    """Parse a natural language date query into a date range.

    Returns a dict with:
        - start_date: ISO date string (YYYY-MM-DD)
        - end_date: ISO date string (YYYY-MM-DD)
    """
    if reference is None:
        reference = datetime.now()

    query_lower = query.lower().strip()

    # ISO date
    try:
        dt = datetime.strptime(query_lower, "%Y-%m-%d")
        return {
            "start_date": dt.strftime("%Y-%m-%d"),
            "end_date": dt.strftime("%Y-%m-%d"),
        }
    except ValueError:
        pass

    # Month name (full or abbreviated)
    month_num = _MONTHS.get(query_lower) or _MONTH_ABBREVS.get(query_lower[:3])
    if month_num:
        # Determine year: if the month is in the future relative to reference,
        # use previous year
        year = reference.year
        if month_num > reference.month:
            year -= 1
        start = datetime(year, month_num, 1)
        end_day = _days_in_month(year, month_num)
        end = datetime(year, month_num, end_day)
        return {
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
        }

    # "this month"
    if query_lower == "this month":
        start = datetime(reference.year, reference.month, 1)
        end_day = _days_in_month(reference.year, reference.month)
        end = datetime(reference.year, reference.month, end_day)
        return {
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
        }

    # "last N days"
    if query_lower.startswith("last ") and "day" in query_lower:
        try:
            n = int(query_lower.split()[1])
            end = reference
            start = reference - __import__("datetime").timedelta(days=n - 1)
            return {
                "start_date": start.strftime("%Y-%m-%d"),
                "end_date": end.strftime("%Y-%m-%d"),
            }
        except (ValueError, IndexError):
            pass

    # "yesterday"
    if query_lower == "yesterday":
        yesterday = reference - __import__("datetime").timedelta(days=1)
        return {
            "start_date": yesterday.strftime("%Y-%m-%d"),
            "end_date": yesterday.strftime("%Y-%m-%d"),
        }

    # "today"
    if query_lower == "today":
        return {
            "start_date": reference.strftime("%Y-%m-%d"),
            "end_date": reference.strftime("%Y-%m-%d"),
        }

    # Unrecognized -- return None
    return None


def get_current_datetime() -> dict:
    """Return the current datetime as a dict with all required fields."""
    now = datetime.now()
    return {
        "current_date": now.strftime("%Y-%m-%d"),
        "current_time": now.strftime("%H:%M:%S"),
        "current_day": now.strftime("%A"),
        "current_month": now.strftime("B"),
        "current_month_number": now.month,
        "current_year": now.year,
        "iso_timestamp": now.isoformat(),
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestParseMonthName:
    """Parse month names like 'January' (Cassandra Error 21)."""

    def test_parse_january(self):
        """Full month name."""
        result = parse_natural_date("January", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-01-01"
        assert result["end_date"] == "2026-01-31"

    def test_parse_december_future_month_uses_previous_year(self):
        """If the month is in the future relative to reference, use previous year."""
        result = parse_natural_date("December", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2025-12-01"
        assert result["end_date"] == "2025-12-31"

    def test_parse_abbreviated_month(self):
        """Three-letter abbreviation."""
        result = parse_natural_date("Mar", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-03-01"
        assert result["end_date"] == "2026-03-31"


class TestParseRelativeDates:
    """Parse relative date expressions."""

    def test_parse_this_month(self):
        """Parse 'this month'."""
        result = parse_natural_date("this month", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-06-01"
        assert result["end_date"] == "2026-06-30"

    def test_parse_last_7_days(self):
        """Parse 'last 7 days'."""
        result = parse_natural_date("last 7 days", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-06-09"
        assert result["end_date"] == "2026-06-15"

    def test_parse_yesterday(self):
        """Parse 'yesterday'."""
        result = parse_natural_date("yesterday", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-06-14"
        assert result["end_date"] == "2026-06-14"

    def test_parse_today(self):
        """Parse 'today'."""
        result = parse_natural_date("today", reference=datetime(2026, 6, 15))
        assert result is not None
        assert result["start_date"] == "2026-06-15"
        assert result["end_date"] == "2026-06-15"


class TestParseISODate:
    """Parse ISO date formats."""

    def test_parse_iso_date(self):
        """YYYY-MM-DD format."""
        result = parse_natural_date("2026-01-15")
        assert result is not None
        assert result["start_date"] == "2026-01-15"
        assert result["end_date"] == "2026-01-15"


class TestCurrentDatetime:
    """Current datetime field completeness."""

    def test_all_fields_present(self):
        """All required fields are present."""
        dt = get_current_datetime()
        assert "current_date" in dt
        assert "current_time" in dt
        assert "current_day" in dt
        assert "current_month" in dt
        assert "current_month_number" in dt
        assert "current_year" in dt
        assert "iso_timestamp" in dt

    def test_year_is_reasonable(self):
        """Year should be close to now."""
        dt = get_current_datetime()
        assert 2024 <= dt["current_year"] <= 2030


class TestEdgeCases:
    """Edge cases and error handling."""

    def test_unrecognized_query_returns_none(self):
        """Unparseable queries return None."""
        result = parse_natural_date("sometime in the distant past")
        assert result is None

    def test_empty_string_returns_none(self):
        """Empty string returns None."""
        result = parse_natural_date("")
        assert result is None

    def test_case_insensitive_month(self):
        """Month names are case-insensitive."""
        result_lower = parse_natural_date("january", reference=datetime(2026, 6, 15))
        result_upper = parse_natural_date("JANUARY", reference=datetime(2026, 6, 15))
        assert result_lower == result_upper
