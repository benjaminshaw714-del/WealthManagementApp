from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import InvestmentTransaction
from .period_filter import apply_period_filter
from .schemas import (
    InvestmentOptionsRead,
    InvestmentTransactionCreate,
    InvestmentTransactionRead,
    PeriodOption,
)

_ZERO_CASH_ACTIONS = frozenset({"security transfer", "stock split", "split"})


def is_zero_cash_action(action: str) -> bool:
    return action.strip().casefold() in _ZERO_CASH_ACTIONS


def _transaction_read(transaction: InvestmentTransaction) -> InvestmentTransactionRead:
    return InvestmentTransactionRead(
        id=transaction.id,
        date=transaction.transaction_date,
        account=transaction.account,
        action=transaction.action,
        symbol=transaction.symbol,
        description=transaction.description,
        quantity=transaction.quantity,
        price=transaction.price,
        feesCents=transaction.fees_cents,
        amountCents=transaction.amount_cents,
    )


def create_investment_transaction(
    session: Session,
    payload: InvestmentTransactionCreate,
) -> InvestmentTransactionRead:
    transaction = InvestmentTransaction(
        transaction_date=payload.date,
        account=payload.account,
        action=payload.action,
        symbol=payload.symbol,
        description=payload.description,
        quantity=payload.quantity,
        price=payload.price,
        fees_cents=payload.feesCents,
        amount_cents=payload.amountCents,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return _transaction_read(transaction)


def list_investment_transactions(
    session: Session,
    start_date: date | None,
    end_date: date | None,
    account: str | None,
    limit: int,
    year: str | None = None,
    month: str | None = None,
) -> list[InvestmentTransactionRead]:
    statement = select(InvestmentTransaction).order_by(
        InvestmentTransaction.transaction_date.desc(),
        InvestmentTransaction.id.desc(),
    )
    if start_date is not None:
        statement = statement.where(InvestmentTransaction.transaction_date >= start_date)
    if end_date is not None:
        statement = statement.where(InvestmentTransaction.transaction_date <= end_date)
    if account is not None:
        statement = statement.where(InvestmentTransaction.account == account)
    statement = apply_period_filter(
        statement,
        InvestmentTransaction.transaction_date,
        year,
        month,
    )
    return [
        _transaction_read(transaction)
        for transaction in session.scalars(statement.limit(limit)).all()
    ]


def get_investment_options(session: Session) -> InvestmentOptionsRead:
    dates = session.scalars(
        select(InvestmentTransaction.transaction_date).distinct()
    ).all()
    months = sorted(
        {date(value.year, value.month, 1) for value in dates},
        reverse=True,
    )
    years = sorted({value.year for value in months}, reverse=True)
    periods = [PeriodOption(id="all", label="All time", kind="all")]
    if dates:
        latest_date = max(dates)
        periods.append(
            PeriodOption(
                id="ytd",
                label=f"Year to date ({latest_date.year})",
                kind="year_to_date",
            )
        )
    periods.extend(
        PeriodOption(id=str(year), label=str(year), kind="year")
        for year in years
    )
    periods.extend(
        PeriodOption(
            id=month.strftime("%Y-%m"),
            label=month.strftime("%B %Y"),
            kind="month",
        )
        for month in months
    )
    accounts = session.scalars(
        select(InvestmentTransaction.account)
        .distinct()
        .order_by(InvestmentTransaction.account)
    ).all()
    return InvestmentOptionsRead(
        periods=periods,
        accounts=accounts,
        latestDate=max(dates) if dates else None,
    )


def create_transaction_from_values(
    session: Session,
    *,
    transaction_date: date,
    account: str,
    action: str,
    symbol: str | None,
    description: str,
    quantity: Decimal | None,
    price: Decimal | None,
    fees_cents: int | None,
    amount_cents: int,
) -> InvestmentTransaction:
    transaction = InvestmentTransaction(
        transaction_date=transaction_date,
        account=account,
        action=action,
        symbol=symbol,
        description=description,
        quantity=quantity,
        price=price,
        fees_cents=fees_cents,
        amount_cents=amount_cents,
    )
    session.add(transaction)
    return transaction
