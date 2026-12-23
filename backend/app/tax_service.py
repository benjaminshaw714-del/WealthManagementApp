from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import TaxTransaction
from .period_filter import apply_period_filter
from .schemas import TaxCreate, TaxRead, TaxUpdate
from .tracking_service import (
    create_transactions,
    forecast_transactions,
    update_transaction,
)

STARTER_TAX_CATEGORIES = (
    "Federal Income Tax",
    "State Income Tax",
    "Social Security (FICA)",
    "Medicare",
    "Local Tax",
    "Property Tax",
    "Estimated / Capital Gains",
    "Other",
)


def _tax_read(transaction: TaxTransaction) -> TaxRead:
    return TaxRead(
        id=transaction.id,
        date=transaction.date,
        category=transaction.category,
        description=transaction.description,
        amountCents=transaction.amount_cents,
        is_estimated=transaction.is_estimated,
    )


def list_tax_categories(session: Session) -> list[str]:
    custom_categories = session.scalars(
        select(TaxTransaction.category)
        .distinct()
        .order_by(func.lower(TaxTransaction.category))
    ).all()
    categories = set(STARTER_TAX_CATEGORIES)
    categories.update(custom_categories)
    return sorted(categories, key=str.casefold)


def create_tax(
    session: Session,
    payload: TaxCreate,
) -> tuple[list[TaxRead], int]:
    entries, replaced_count = create_transactions(session, TaxTransaction, payload)
    return [_tax_read(entry) for entry in entries], replaced_count


def update_tax(
    session: Session,
    tax_id: int,
    payload: TaxUpdate,
) -> TaxRead:
    transaction = update_transaction(session, TaxTransaction, tax_id, payload)
    return _tax_read(transaction)


def list_taxes(
    session: Session,
    start_date: date | None,
    end_date: date | None,
    limit: int,
    year: str | None = None,
    month: str | None = None,
) -> list[TaxRead]:
    statement = select(TaxTransaction).order_by(
        TaxTransaction.date.desc(), TaxTransaction.id.desc()
    )
    if start_date is not None:
        statement = statement.where(TaxTransaction.date >= start_date)
    if end_date is not None:
        statement = statement.where(TaxTransaction.date <= end_date)
    statement = apply_period_filter(statement, TaxTransaction.date, year, month)
    return [
        _tax_read(transaction)
        for transaction in session.scalars(statement.limit(limit)).all()
    ]


def forecast_taxes(
    session: Session,
    source_year: int,
    target_year: int,
    adjustment_percent: float,
    replace_existing_estimates: bool,
) -> tuple[int, int]:
    return forecast_transactions(
        session,
        TaxTransaction,
        source_year,
        target_year,
        adjustment_percent,
        replace_existing_estimates,
    )
