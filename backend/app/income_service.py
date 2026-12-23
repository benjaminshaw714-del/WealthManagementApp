from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import IncomeTransaction
from .period_filter import apply_period_filter
from .schemas import IncomeCreate, IncomeRead, IncomeUpdate
from .tracking_service import (
    create_transactions,
    forecast_transactions,
    update_transaction,
)

STARTER_INCOME_CATEGORIES = (
    "Salary",
    "Bonus",
    "Interest",
    "Tax Refund",
    "Side Income",
    "Other",
)


def _income_read(transaction: IncomeTransaction) -> IncomeRead:
    return IncomeRead(
        id=transaction.id,
        date=transaction.date,
        category=transaction.category,
        description=transaction.description,
        amountCents=transaction.amount_cents,
        is_estimated=transaction.is_estimated,
    )


def list_income_categories(session: Session) -> list[str]:
    custom_categories = session.scalars(
        select(IncomeTransaction.category)
        .distinct()
        .order_by(func.lower(IncomeTransaction.category))
    ).all()
    categories = {category for category in STARTER_INCOME_CATEGORIES}
    categories.update(custom_categories)
    return sorted(categories, key=str.casefold)


def create_income(
    session: Session,
    payload: IncomeCreate,
) -> tuple[list[IncomeRead], int]:
    entries, replaced_count = create_transactions(session, IncomeTransaction, payload)
    return [_income_read(entry) for entry in entries], replaced_count


def update_income(
    session: Session,
    income_id: int,
    payload: IncomeUpdate,
) -> IncomeRead:
    transaction = update_transaction(session, IncomeTransaction, income_id, payload)
    return _income_read(transaction)


def list_incomes(
    session: Session,
    start_date: date | None,
    end_date: date | None,
    limit: int,
    year: str | None = None,
    month: str | None = None,
) -> list[IncomeRead]:
    statement = select(IncomeTransaction).order_by(
        IncomeTransaction.date.desc(), IncomeTransaction.id.desc()
    )
    if start_date is not None:
        statement = statement.where(IncomeTransaction.date >= start_date)
    if end_date is not None:
        statement = statement.where(IncomeTransaction.date <= end_date)
    statement = apply_period_filter(statement, IncomeTransaction.date, year, month)
    return [
        _income_read(transaction)
        for transaction in session.scalars(statement.limit(limit)).all()
    ]


def forecast_income(
    session: Session,
    source_year: int,
    target_year: int,
    adjustment_percent: float,
    replace_existing_estimates: bool,
) -> tuple[int, int]:
    return forecast_transactions(
        session,
        IncomeTransaction,
        source_year,
        target_year,
        adjustment_percent,
        replace_existing_estimates,
    )
