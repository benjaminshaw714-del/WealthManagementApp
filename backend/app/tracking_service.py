from calendar import monthrange
from datetime import date
from typing import Protocol, TypeVar

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import IncomeTransaction, TaxTransaction
from .month_spreading import spread_monthly_amount

Transaction = TypeVar("Transaction", IncomeTransaction, TaxTransaction)


class TransactionPayload(Protocol):
    date: date | None
    start_month: str | None
    end_month: str | None
    category: str
    description: str | None
    amountCents: int
    is_estimated: bool
    replace_estimated: bool


class TransactionUpdatePayload(Protocol):
    date: date
    category: str
    description: str | None
    amountCents: int
    is_estimated: bool


def create_transactions(
    session: Session,
    model: type[Transaction],
    payload: TransactionPayload,
) -> tuple[list[Transaction], int]:
    entries: list[Transaction] = []
    if payload.date is not None:
        entries.append(
            model(
                date=payload.date,
                category=payload.category,
                description=payload.description,
                amount_cents=payload.amountCents,
                is_estimated=payload.is_estimated,
            )
        )
        period_start = payload.date.replace(day=1)
        period_end = payload.date.replace(
            day=monthrange(payload.date.year, payload.date.month)[1]
        )
    else:
        spread = spread_monthly_amount(
            payload.start_month,
            payload.end_month,
            payload.amountCents,
        )
        for entry_date, amount_cents in spread:
            entries.append(
                model(
                    date=date.fromisoformat(entry_date),
                    category=payload.category,
                    description=payload.description,
                    amount_cents=amount_cents,
                    is_estimated=payload.is_estimated,
                )
            )
        period_start = date.fromisoformat(spread[0][0])
        end_year, end_month = map(int, payload.end_month.split("-"))
        period_end = date(end_year, end_month, monthrange(end_year, end_month)[1])

    replaced_count = 0
    if payload.replace_estimated:
        result = session.execute(
            delete(model).where(
                model.is_estimated.is_(True),
                func.lower(model.category) == payload.category.lower(),
                model.date >= period_start,
                model.date <= period_end,
            )
        )
        replaced_count = result.rowcount or 0

    session.add_all(entries)
    session.flush()
    session.commit()
    return entries, replaced_count


def update_transaction(
    session: Session,
    model: type[Transaction],
    transaction_id: int,
    payload: TransactionUpdatePayload,
) -> Transaction:
    transaction = session.get(model, transaction_id)
    if transaction is None:
        raise LookupError("Transaction was not found.")
    transaction.date = payload.date
    transaction.category = payload.category
    transaction.description = payload.description
    transaction.amount_cents = payload.amountCents
    transaction.is_estimated = payload.is_estimated
    session.commit()
    session.refresh(transaction)
    return transaction


def list_transactions(
    session: Session,
    model: type[Transaction],
    start_date: date | None,
    end_date: date | None,
    limit: int,
) -> list[Transaction]:
    statement = select(model).order_by(model.date.desc(), model.id.desc())
    if start_date is not None:
        statement = statement.where(model.date >= start_date)
    if end_date is not None:
        statement = statement.where(model.date <= end_date)
    return list(session.scalars(statement.limit(limit)).all())


def forecast_transactions(
    session: Session,
    model: type[Transaction],
    source_year: int,
    target_year: int,
    adjustment_percent: float,
    replace_existing_estimates: bool,
) -> tuple[int, int]:
    source_start = date(source_year, 1, 1)
    source_end = date(source_year + 1, 1, 1)
    source_rows = list(
        session.scalars(
            select(model)
            .where(model.date >= source_start, model.date < source_end)
            .order_by(model.date, model.id)
        ).all()
    )
    if not source_rows:
        raise LookupError(f"No transactions were found for source year {source_year}.")

    actual_categories = {
        row.category.lower()
        for row in source_rows
        if not row.is_estimated
    }
    rows_to_copy = [
        row
        for row in source_rows
        if (
            row.category.lower() in actual_categories
            and not row.is_estimated
        )
        or row.category.lower() not in actual_categories
    ]

    multiplier = 1 + adjustment_percent / 100
    if multiplier <= 0:
        raise ValueError("adjustment_percent must be greater than -100.")
    forecast_rows: list[Transaction] = []
    for row in rows_to_copy:
        amount_cents = round(row.amount_cents * multiplier)
        if amount_cents <= 0:
            raise ValueError(
                "The adjustment would produce a forecast amount below one cent."
            )
        try:
            forecast_date = row.date.replace(year=target_year)
        except ValueError:
            forecast_date = date(target_year, 2, 28)
        forecast_rows.append(
            model(
                date=forecast_date,
                category=row.category,
                description=row.description,
                amount_cents=amount_cents,
                is_estimated=True,
            )
        )

    replaced_count = 0
    if replace_existing_estimates:
        result = session.execute(
            delete(model).where(
                model.is_estimated.is_(True),
                model.date >= date(target_year, 1, 1),
                model.date < date(target_year + 1, 1, 1),
            )
        )
        replaced_count = result.rowcount or 0

    session.add_all(forecast_rows)
    session.flush()
    session.commit()
    return len(forecast_rows), replaced_count
