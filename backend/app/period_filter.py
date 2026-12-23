from datetime import date
from typing import Any

from sqlalchemy import extract


def apply_period_filter(statement: Any, date_column: Any, year: str | None, month: str | None):
    if year and year != "all":
        start = date(int(year), 1, 1)
        statement = statement.where(date_column >= start, date_column < date(int(year) + 1, 1, 1))
    if month and month != "all":
        statement = statement.where(extract("month", date_column) == int(month))
    return statement


def resolve_period(period: str, year: str | None, month: str | None) -> tuple[str, str]:
    if year is not None or month is not None:
        return year or "all", month or "all"
    if period == "ytd":
        return "ytd", "all"
    if period == "all":
        return "all", "all"
    if len(period) == 4:
        return period, "all"
    year_text, month_text = period.split("-")
    return year_text, month_text
