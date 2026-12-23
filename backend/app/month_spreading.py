import re
from calendar import monthrange
from datetime import date


_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def spread_monthly_amount(
    start_month: str,
    end_month: str,
    amount_cents: int,
) -> list[tuple[str, int]]:
    if not _MONTH_PATTERN.fullmatch(start_month) or not _MONTH_PATTERN.fullmatch(end_month):
        raise ValueError("Months must use YYYY-MM format.")

    start = date.fromisoformat(f"{start_month}-01")
    end = date.fromisoformat(f"{end_month}-01")
    if start > end:
        raise ValueError("start_month must be on or before end_month.")

    month_count = (end.year - start.year) * 12 + end.month - start.month + 1
    if amount_cents <= 0 or amount_cents < month_count:
        raise ValueError("The total must be at least one cent per month.")

    monthly_amount, remainder = divmod(amount_cents, month_count)
    spread: list[tuple[str, int]] = []
    for offset in range(month_count):
        month_index = start.year * 12 + start.month - 1 + offset
        year, month_zero_based = divmod(month_index, 12)
        amount = monthly_amount + (remainder if offset == month_count - 1 else 0)
        spread.append((date(year, month_zero_based + 1, 1).isoformat(), amount))
    if sum(amount for _, amount in spread) != amount_cents:
        raise RuntimeError("Monthly amount distribution did not preserve the total.")
    return spread
