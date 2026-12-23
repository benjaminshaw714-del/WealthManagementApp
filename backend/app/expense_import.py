import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Expense, ExpenseCategory, ExpenseCsvImport, ExpenseSubcategory
from .schemas import ExpenseCsvImportRead

MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 25_000
MAX_REPORTED_ERRORS = 100

_HEADER_ALIASES = {
    "date": "date",
    "expense_date": "date",
    "transaction_date": "date",
    "broad_category": "broad_category",
    "category": "broad_category",
    "subcategory": "subcategory",
    "sub_category": "subcategory",
    "description": "description",
    "memo": "description",
    "details": "description",
    "amount": "amount",
    "amount_dollars": "amount",
    "amount_usd": "amount",
}
_REQUIRED_COLUMNS = {"date", "broad_category", "subcategory", "description", "amount"}


class CsvImportValidationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


class CsvAlreadyImportedError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedExpense:
    row_number: int
    expense_date: date
    broad_category: str
    subcategory: str
    description: str
    amount_cents: int


def _normalize_header(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")
    return _HEADER_ALIASES.get(normalized, normalized)


def _parse_date(value: str) -> date:
    cleaned = value.strip()
    formats = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%Y/%m/%d")
    for date_format in formats:
        try:
            return (
                date.fromisoformat(cleaned)
                if date_format == "%Y-%m-%d"
                else datetime.strptime(cleaned, date_format).date()
            )
        except ValueError:
            continue
    raise ValueError("use YYYY-MM-DD or M/D/YYYY (a full date is required)")


def _parse_amount(value: str) -> int:
    cleaned = value.strip()
    if len(cleaned) > 32:
        raise ValueError("amount is too large")
    if not re.fullmatch(r"\$?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", cleaned):
        raise ValueError("use a positive dollar amount with at most two decimal places")
    cleaned = cleaned.removeprefix("$").replace(",", "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as error:
        raise ValueError("amount must be a number, optionally with a dollar sign and commas") from error
    if not amount.is_finite() or amount <= 0:
        raise ValueError("amount must be greater than zero")
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError("amount cannot have more than two decimal places")
    if cents > 2**63 - 1:
        raise ValueError("amount is too large to store")
    return int(cents)


def _parse_csv(content: bytes) -> list[ParsedExpense]:
    if not content:
        raise CsvImportValidationError(["The selected CSV file is empty."])
    if len(content) > MAX_CSV_BYTES:
        raise CsvImportValidationError(["CSV file exceeds the 10 MB limit."])
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CsvImportValidationError(["CSV must be encoded as UTF-8."]) from error

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        raise CsvImportValidationError(["CSV must include a header row."])

    normalized_headers = [_normalize_header(header or "") for header in reader.fieldnames]
    duplicates = sorted({header for header in normalized_headers if normalized_headers.count(header) > 1})
    if duplicates:
        raise CsvImportValidationError(
            [f"CSV has duplicate columns after normalization: {', '.join(duplicates)}."]
        )
    missing_columns = sorted(_REQUIRED_COLUMNS - set(normalized_headers))
    if missing_columns:
        names = ", ".join(column.replace("_", " ") for column in missing_columns)
        raise CsvImportValidationError([f"CSV is missing required columns: {names}."])

    try:
        raw_rows = list(reader)
    except csv.Error as error:
        raise CsvImportValidationError([f"Could not parse CSV: {error}."]) from error
    if len(raw_rows) > MAX_CSV_ROWS:
        raise CsvImportValidationError([f"CSV exceeds the {MAX_CSV_ROWS:,}-row limit."])

    rows: list[ParsedExpense] = []
    errors: list[str] = []
    for row_number, raw_row in enumerate(raw_rows, start=2):
        if None in raw_row:
            errors.append(f"Row {row_number}: too many values for the header columns.")
            continue
        row = {
            normalized_headers[index]: (raw_row.get(reader.fieldnames[index]) or "").strip()
            for index in range(len(normalized_headers))
        }
        if not any(row.values()):
            continue

        row_errors: list[str] = []
        for column in _REQUIRED_COLUMNS:
            if not row[column]:
                row_errors.append(f"{column.replace('_', ' ')} is required")

        parsed_date: date | None = None
        amount_cents: int | None = None
        if row["date"]:
            try:
                parsed_date = _parse_date(row["date"])
            except ValueError as error:
                row_errors.append(f"date {error}")
        if row["amount"]:
            try:
                amount_cents = _parse_amount(row["amount"])
            except ValueError as error:
                row_errors.append(f"amount {error}")
        for column in ("broad_category", "subcategory"):
            if len(row[column]) > 80:
                row_errors.append(f"{column.replace('_', ' ')} must be 80 characters or fewer")
        if len(row["description"]) > 1000:
            row_errors.append("description must be 1,000 characters or fewer")

        if row_errors:
            errors.append(f"Row {row_number}: {'; '.join(row_errors)}.")
        elif parsed_date is not None and amount_cents is not None:
            rows.append(
                ParsedExpense(
                    row_number=row_number,
                    expense_date=parsed_date,
                    broad_category=row["broad_category"],
                    subcategory=row["subcategory"],
                    description=row["description"],
                    amount_cents=amount_cents,
                )
            )
        if len(errors) >= MAX_REPORTED_ERRORS:
            errors.append(f"Stopped after {MAX_REPORTED_ERRORS} validation errors.")
            break

    if errors:
        raise CsvImportValidationError(errors)
    if not rows:
        raise CsvImportValidationError(["CSV contains no expense rows."])
    return rows


def import_expenses_csv(session: Session, content: bytes, filename: str) -> ExpenseCsvImportRead:
    if not filename.lower().endswith(".csv"):
        raise CsvImportValidationError(["Please select a .csv file."])
    if len(filename) > 255:
        raise CsvImportValidationError(["Filename must be 255 characters or fewer."])

    file_hash = hashlib.sha256(content).hexdigest()
    already_imported = session.scalar(
        select(ExpenseCsvImport.id).where(ExpenseCsvImport.sha256 == file_hash)
    )
    if already_imported is not None:
        raise CsvAlreadyImportedError(
            "This exact CSV file has already been imported. Choose a different file to avoid duplicate expenses."
        )

    rows = _parse_csv(content)
    categories = session.scalars(select(ExpenseCategory)).all()
    categories_by_name = {category.name.casefold(): category for category in categories}
    subcategories = session.scalars(select(ExpenseSubcategory)).all()
    subcategories_by_key = {
        (subcategory.category_id, subcategory.name.casefold()): subcategory
        for subcategory in subcategories
    }

    categories_created = 0
    subcategories_created = 0
    with session.begin_nested():
        for row in rows:
            category_key = row.broad_category.casefold()
            category = categories_by_name.get(category_key)
            if category is None:
                category = ExpenseCategory(name=row.broad_category)
                session.add(category)
                session.flush()
                categories_by_name[category_key] = category
                categories_created += 1

            subcategory_key = (category.id, row.subcategory.casefold())
            subcategory = subcategories_by_key.get(subcategory_key)
            if subcategory is None:
                subcategory = ExpenseSubcategory(
                    category_id=category.id,
                    name=row.subcategory,
                )
                session.add(subcategory)
                session.flush()
                subcategories_by_key[subcategory_key] = subcategory
                subcategories_created += 1

            session.add(
                Expense(
                    expense_date=row.expense_date,
                    subcategory_id=subcategory.id,
                    description=row.description,
                    amount_cents=row.amount_cents,
                )
            )

        session.add(
            ExpenseCsvImport(
                sha256=file_hash,
                filename=filename,
                rows_imported=len(rows),
            )
        )
        session.flush()
    session.commit()

    return ExpenseCsvImportRead(
        filename=filename,
        rowsImported=len(rows),
        categoriesCreated=categories_created,
        subcategoriesCreated=subcategories_created,
    )
