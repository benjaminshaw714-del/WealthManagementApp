from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .expense_service import DEFAULT_CATEGORIES, seed_expense_categories
from .models import (
    Expense,
    ExpenseCategory,
    ExpenseSubcategory,
    ExpenseCsvImport,
    IncomeTransaction,
    InvestmentCsvImport,
    InvestmentTransaction,
    TaxTransaction,
)

_TRANSACTION_MODELS = (
    Expense,
    IncomeTransaction,
    TaxTransaction,
    InvestmentTransaction,
)
_EXPENSE_AMOUNTS_CENTS = {
    "Housing": 185_000,
    "Food": 68_000,
    "Transportation": 42_000,
    "Health": 24_000,
    "Entertainment": 31_000,
    "Travel": 19_000,
    "Philanthropy": 12_000,
}
_SYMBOLS = ("VTI", "VXUS", "SCHD", "BND")
_PRICES = {
    "VTI": Decimal("250"),
    "VXUS": Decimal("65"),
    "SCHD": Decimal("80"),
    "BND": Decimal("72"),
}
_ACCOUNTS = ("Taxable Brokerage", "Roth IRA")


def has_transactions(session: Session) -> bool:
    return any(
        session.scalar(select(model.id).limit(1)) is not None
        for model in _TRANSACTION_MODELS
    )


def _ensure_expense_categories(session: Session) -> dict[str, ExpenseSubcategory]:
    seed_expense_categories(session)
    categories = {
        category.name: category
        for category in session.scalars(select(ExpenseCategory)).all()
    }
    subcategories: dict[str, ExpenseSubcategory] = {}
    for category_name, names in DEFAULT_CATEGORIES.items():
        category = categories.get(category_name)
        if category is None:
            category = ExpenseCategory(name=category_name)
            session.add(category)
            session.flush()
            categories[category_name] = category
        existing = {
            subcategory.name: subcategory
            for subcategory in session.scalars(
                select(ExpenseSubcategory).where(
                    ExpenseSubcategory.category_id == category.id
                )
            ).all()
        }
        for subcategory_name in names:
            subcategory = existing.get(subcategory_name)
            if subcategory is None:
                subcategory = ExpenseSubcategory(
                    category_id=category.id,
                    name=subcategory_name,
                )
                session.add(subcategory)
                session.flush()
            subcategories.setdefault(category_name, subcategory)
    return subcategories


def seed_demo_data(session: Session, today: date | None = None) -> int:
    """Seed an empty demo database and return the number of inserted transactions."""
    if has_transactions(session):
        return 0

    today = today or date.today()
    first_year = today.year - 2
    subcategories = _ensure_expense_categories(session)
    rows_added = 0

    for year in range(first_year, today.year + 1):
        final_month = today.month if year == today.year else 12
        for month in range(1, final_month + 1):
            transaction_date = date(year, month, 5)
            income_cents = 680_000 + ((month % 4) * 2_500)
            session.add(
                IncomeTransaction(
                    date=transaction_date,
                    category="Salary",
                    description="Monthly salary",
                    amount_cents=income_cents,
                    is_estimated=year == today.year,
                )
            )
            rows_added += 1
            if month == 12:
                session.add(
                    IncomeTransaction(
                        date=date(year, month, 10),
                        category="Bonus",
                        description="Annual performance bonus",
                        amount_cents=150_000,
                        is_estimated=year == today.year,
                    )
                )
                rows_added += 1
            if month in (3, 6, 9, 12):
                session.add(
                    IncomeTransaction(
                        date=date(year, month, 8),
                        category="Interest",
                        description="Quarterly interest",
                        amount_cents=2_500,
                        is_estimated=year == today.year,
                    )
                )
                rows_added += 1

            session.add_all(
                (
                    TaxTransaction(
                        date=date(year, month, 6),
                        category="Federal Income Tax",
                        description="Federal income tax withholding",
                        amount_cents=102_000 + month * 100,
                        is_estimated=year == today.year,
                    ),
                    TaxTransaction(
                        date=date(year, month, 6),
                        category="State Income Tax",
                        description="State income tax withholding",
                        amount_cents=28_000 + month * 50,
                        is_estimated=year == today.year,
                    ),
                    TaxTransaction(
                        date=date(year, month, 6),
                        category="Social Security (FICA)",
                        description="Social Security withholding",
                        amount_cents=42_000 + month * 25,
                        is_estimated=year == today.year,
                    ),
                    TaxTransaction(
                        date=date(year, month, 6),
                        category="Medicare",
                        description="Medicare withholding",
                        amount_cents=10_000 + month * 10,
                        is_estimated=year == today.year,
                    ),
                )
            )
            rows_added += 4

            for category_name, base_amount in _EXPENSE_AMOUNTS_CENTS.items():
                amount_cents = base_amount + (month * 125)
                session.add(
                    Expense(
                        expense_date=date(year, month, 7),
                        subcategory_id=subcategories[category_name].id,
                        description=f"{category_name} monthly expenses",
                        amount_cents=amount_cents,
                    )
                )
                rows_added += 1

            for account_index, account in enumerate(_ACCOUNTS):
                contribution_cents = 90_000 + account_index * 30_000 + month * 500
                session.add(
                    InvestmentTransaction(
                        transaction_date=transaction_date,
                        account=account,
                        action="transfer",
                        description="Monthly investment contribution",
                        amount_cents=contribution_cents,
                    )
                )
                rows_added += 1

                symbol = _SYMBOLS[(month + year + account_index) % len(_SYMBOLS)]
                price = _PRICES[symbol]
                quantity = (
                    Decimal(contribution_cents) / Decimal(100) / price
                ).quantize(Decimal("0.00000001"))
                session.add(
                    InvestmentTransaction(
                        transaction_date=date(year, month, 7),
                        account=account,
                        action="buy",
                        symbol=symbol,
                        description=f"Monthly {symbol} purchase",
                        quantity=quantity,
                        price=price,
                        amount_cents=-contribution_cents,
                    )
                )
                rows_added += 1

                if month in (3, 6, 9, 12):
                    dividend_cents = 1_500 + account_index * 500 + month * 10
                    drip_symbol = _SYMBOLS[(month + account_index) % len(_SYMBOLS)]
                    drip_price = _PRICES[drip_symbol]
                    drip_quantity = (
                        Decimal(dividend_cents) / Decimal(100) / drip_price
                    ).quantize(Decimal("0.00000001"))
                    session.add_all(
                        (
                            InvestmentTransaction(
                                transaction_date=date(year, month, 8),
                                account=account,
                                action="drip_dividend",
                                symbol=drip_symbol,
                                description=f"{drip_symbol} reinvested dividend",
                                amount_cents=dividend_cents,
                            ),
                            InvestmentTransaction(
                                transaction_date=date(year, month, 8),
                                account=account,
                                action="drip_buy",
                                symbol=drip_symbol,
                                description=f"Reinvested {drip_symbol} dividend",
                                quantity=drip_quantity,
                                price=drip_price,
                                amount_cents=-dividend_cents,
                            ),
                        )
                    )
                    rows_added += 2
                if month in (2, 5, 8, 11):
                    session.add(
                        InvestmentTransaction(
                            transaction_date=date(year, month, 9),
                            account=account,
                            action="cash_income_dividend",
                            symbol=symbol,
                            description=f"{symbol} cash dividend",
                            amount_cents=1_200 + account_index * 300,
                        )
                    )
                    rows_added += 1

    session.commit()
    return rows_added


def reset_demo_data(session: Session) -> None:
    """Remove demo transactions and import history, retaining category taxonomy."""
    for model in (
        ExpenseCsvImport,
        InvestmentCsvImport,
        Expense,
        IncomeTransaction,
        TaxTransaction,
        InvestmentTransaction,
    ):
        session.query(model).delete(synchronize_session=False)
    session.commit()
