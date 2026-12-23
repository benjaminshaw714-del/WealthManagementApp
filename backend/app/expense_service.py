from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Expense, ExpenseCategory, ExpenseSubcategory
from .period_filter import apply_period_filter
from .schemas import (
    ExpenseCategoryRead,
    ExpenseCategoryUpdate,
    ExpenseCreate,
    ExpenseRead,
    ExpenseSubcategoryCreate,
    ExpenseSubcategoryRead,
    ExpenseSubcategoryUpdate,
    ExpenseUpdate,
)
from .month_spreading import spread_monthly_amount

DEFAULT_CATEGORIES = {
    "Housing": ("Rent", "Electricity", "Internet", "Water", "Insurance", "Maintenance"),
    "Food": ("Groceries", "Restaurants", "Coffee"),
    "Transportation": ("Fuel", "Public transit", "Rideshare", "Vehicle maintenance"),
    "Health": ("Medical", "Pharmacy", "Health insurance"),
    "Entertainment": ("Streaming", "Events", "Hobbies"),
    "Travel": ("Flights", "Lodging", "Local transportation"),
    "Philanthropy": ("Donations", "Gifts"),
}


def seed_expense_categories(session: Session) -> None:
    if session.scalar(select(ExpenseCategory.id).limit(1)) is not None:
        return

    for name, subcategories in DEFAULT_CATEGORIES.items():
        category = ExpenseCategory(name=name)
        session.add(category)
        session.flush()
        session.add_all(
            ExpenseSubcategory(category_id=category.id, name=subcategory)
            for subcategory in subcategories
        )
    session.commit()


def list_expense_categories(session: Session) -> list[ExpenseCategoryRead]:
    categories = session.scalars(
        select(ExpenseCategory).order_by(func.lower(ExpenseCategory.name), ExpenseCategory.id)
    ).all()
    subcategories = session.scalars(
        select(ExpenseSubcategory).order_by(func.lower(ExpenseSubcategory.name), ExpenseSubcategory.id)
    ).all()
    by_category: dict[int, list[ExpenseSubcategoryRead]] = {}
    for subcategory in subcategories:
        by_category.setdefault(subcategory.category_id, []).append(
            ExpenseSubcategoryRead(id=subcategory.id, name=subcategory.name)
        )

    return [
        ExpenseCategoryRead(
            id=category.id,
            name=category.name,
            subcategories=by_category.get(category.id, []),
        )
        for category in categories
    ]


def create_expense_category(session: Session, name: str) -> ExpenseCategoryRead:
    normalized_name = name.strip()
    existing = session.scalar(
        select(ExpenseCategory).where(func.lower(ExpenseCategory.name) == normalized_name.lower())
    )
    if existing is not None:
        raise ValueError("A broad category with this name already exists.")

    category = ExpenseCategory(name=normalized_name)
    session.add(category)
    session.commit()
    session.refresh(category)
    return ExpenseCategoryRead(id=category.id, name=category.name, subcategories=[])


def create_expense_subcategory(
    session: Session,
    category_id: int,
    name: str,
) -> ExpenseSubcategoryRead:
    category = session.get(ExpenseCategory, category_id)
    if category is None:
        raise LookupError("Broad category was not found.")

    normalized_name = name.strip()
    existing = session.scalar(
        select(ExpenseSubcategory).where(
            ExpenseSubcategory.category_id == category_id,
            func.lower(ExpenseSubcategory.name) == normalized_name.lower(),
        )
    )
    if existing is not None:
        raise ValueError("A subcategory with this name already exists in this broad category.")

    subcategory = ExpenseSubcategory(category_id=category_id, name=normalized_name)
    session.add(subcategory)
    session.commit()
    session.refresh(subcategory)
    return ExpenseSubcategoryRead(id=subcategory.id, name=subcategory.name)


def update_expense_category(
    session: Session,
    category_id: int,
    payload: ExpenseCategoryUpdate,
) -> ExpenseCategoryRead:
    category = session.get(ExpenseCategory, category_id)
    if category is None:
        raise LookupError("Broad category was not found.")
    existing = session.scalar(
        select(ExpenseCategory).where(
            func.lower(ExpenseCategory.name) == payload.name.lower(),
            ExpenseCategory.id != category_id,
        )
    )
    if existing is not None:
        raise ValueError("A broad category with this name already exists.")
    category.name = payload.name
    session.commit()
    session.refresh(category)
    return next(
        item for item in list_expense_categories(session) if item.id == category.id
    )


def update_expense_subcategory(
    session: Session,
    subcategory_id: int,
    payload: ExpenseSubcategoryUpdate,
) -> ExpenseSubcategoryRead:
    subcategory = session.get(ExpenseSubcategory, subcategory_id)
    if subcategory is None:
        raise LookupError("Subcategory was not found.")
    existing = session.scalar(
        select(ExpenseSubcategory).where(
            ExpenseSubcategory.category_id == subcategory.category_id,
            func.lower(ExpenseSubcategory.name) == payload.name.lower(),
            ExpenseSubcategory.id != subcategory_id,
        )
    )
    if existing is not None:
        raise ValueError("A subcategory with this name already exists in this broad category.")
    subcategory.name = payload.name
    session.commit()
    session.refresh(subcategory)
    return ExpenseSubcategoryRead(id=subcategory.id, name=subcategory.name)


def _expense_read(session: Session, expense: Expense) -> ExpenseRead:
    subcategory = session.get(ExpenseSubcategory, expense.subcategory_id)
    if subcategory is None:
        raise RuntimeError(f"Expense {expense.id} references a missing subcategory.")
    category = session.get(ExpenseCategory, subcategory.category_id)
    if category is None:
        raise RuntimeError(f"Expense subcategory {subcategory.id} references a missing category.")
    return ExpenseRead(
        id=expense.id,
        date=expense.expense_date,
        broadCategory=category.name,
        subcategory=subcategory.name,
        description=expense.description,
        amountCents=expense.amount_cents,
    )


def create_expense(
    session: Session,
    payload: ExpenseCreate,
) -> ExpenseRead | list[ExpenseRead]:
    subcategory = session.get(ExpenseSubcategory, payload.subcategoryId)
    if subcategory is None:
        raise LookupError("Choose a valid subcategory.")
    if (
        payload.broad_category_id is not None
        and subcategory.category_id != payload.broad_category_id
    ):
        raise LookupError("The chosen subcategory does not belong to the selected category.")

    if payload.date is not None:
        dated_amounts = [(payload.date, payload.amountCents)]
    else:
        assert payload.start_month is not None and payload.end_month is not None
        dated_amounts = spread_monthly_amount(
            payload.start_month,
            payload.end_month,
            payload.amountCents,
        )
    expenses = [
        Expense(
            expense_date=(
                date.fromisoformat(expense_date)
                if isinstance(expense_date, str)
                else expense_date
            ),
            subcategory_id=payload.subcategoryId,
            description=payload.description,
            amount_cents=amount_cents,
        )
        for expense_date, amount_cents in dated_amounts
    ]
    session.add_all(expenses)
    session.flush()
    session.commit()
    records = [_expense_read(session, expense) for expense in expenses]
    return records[0] if payload.date is not None else records


def update_expense(
    session: Session,
    expense_id: int,
    payload: ExpenseUpdate,
) -> ExpenseRead:
    expense = session.get(Expense, expense_id)
    if expense is None:
        raise LookupError("Expense was not found.")
    subcategory = session.get(ExpenseSubcategory, payload.subcategoryId)
    if subcategory is None:
        raise LookupError("Choose a valid subcategory.")
    if (
        payload.broad_category_id is not None
        and subcategory.category_id != payload.broad_category_id
    ):
        raise LookupError("The chosen subcategory does not belong to the selected category.")
    expense.expense_date = payload.date
    expense.subcategory_id = payload.subcategoryId
    expense.description = payload.description
    expense.amount_cents = payload.amountCents
    session.commit()
    session.refresh(expense)
    return _expense_read(session, expense)


def list_expenses(
    session: Session,
    start_date: date | None,
    end_date: date | None,
    limit: int,
    year: str | None = None,
    month: str | None = None,
) -> list[ExpenseRead]:
    statement = select(Expense).order_by(Expense.expense_date.desc(), Expense.id.desc())
    if start_date is not None:
        statement = statement.where(Expense.expense_date >= start_date)
    if end_date is not None:
        statement = statement.where(Expense.expense_date <= end_date)
    statement = apply_period_filter(statement, Expense.expense_date, year, month)
    expenses = session.scalars(statement.limit(limit)).all()
    return [_expense_read(session, expense) for expense in expenses]
