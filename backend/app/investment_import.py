import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .investment_service import create_transaction_from_values, is_zero_cash_action
from .models import InvestmentCsvImport, InvestmentTransaction
from .schemas import InvestmentCsvImportRead

MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 25_000
MAX_REPORTED_ERRORS = 100

_HEADER_ALIASES = {
    "date": "date",
    "run_date": "date",
    "transaction_date": "date",
    "account": "account",
    "account_name": "account",
    "action": "action",
    "symbol": "symbol",
    "ticker": "symbol",
    "description": "description",
    "details": "description",
    "quantity": "quantity",
    "shares": "quantity",
    "price": "price",
    "fees_comm": "fees",
    "fees_and_comm": "fees",
    "fees_commission": "fees",
    "fees": "fees",
    "commission": "fees",
    "amount": "amount",
    "net_amount": "amount",
}
_REQUIRED_COLUMNS = {"date", "account", "action"}
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%Y/%m/%d")
_MONEY_PATTERN = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?")
_DECIMAL_PATTERN = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,8})?")


class InvestmentCsvValidationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


class InvestmentCsvAlreadyImportedError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedInvestmentTransaction:
    transaction_date: date
    account: str
    action: str
    symbol: str | None
    description: str
    quantity: Decimal | None
    price: Decimal | None
    fees_cents: int | None
    amount_cents: int


def _normalize_header(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")
    return _HEADER_ALIASES.get(normalized, normalized)


def _parse_date(value: str) -> date:
    cleaned = value.strip()
    for date_format in _DATE_FORMATS:
        try:
            if date_format == "%Y-%m-%d":
                return date.fromisoformat(cleaned)
            return datetime.strptime(cleaned, date_format).date()
        except ValueError:
            continue
    raise ValueError("use YYYY-MM-DD or M/D/YYYY (a full date is required)")


def _parse_money(value: str, *, signed: bool) -> int:
    cleaned = value.strip().replace("$", "").replace(" ", "")
    negative_parentheses = cleaned.startswith("(") and cleaned.endswith(")")
    if negative_parentheses:
        cleaned = cleaned[1:-1]
    sign = 1
    if cleaned.startswith(("-", "+")):
        sign = -1 if cleaned[0] == "-" else 1
        cleaned = cleaned[1:]
    if negative_parentheses:
        if sign < 0:
            raise ValueError("amount has conflicting negative signs")
        sign = -1
    if len(cleaned) > 40 or not _MONEY_PATTERN.fullmatch(cleaned):
        raise ValueError("use a dollar amount with at most two decimal places")
    if sign < 0 and not signed:
        raise ValueError("fees and commissions cannot be negative")
    try:
        amount = Decimal(cleaned.replace(",", "")) * sign
    except InvalidOperation as error:
        raise ValueError("amount must be numeric") from error
    if abs(amount) > Decimal(2**63 - 1) / 100:
        raise ValueError("amount is too large to store")
    cents = amount * 100
    if not cents.is_finite() or cents != cents.to_integral_value():
        raise ValueError("amount cannot have more than two decimal places")
    if abs(cents) > 2**63 - 1:
        raise ValueError("amount is too large to store")
    return int(cents)


def _parse_decimal(value: str) -> Decimal | None:
    cleaned = value.strip().replace("$", "").replace(" ", "")
    if not cleaned or cleaned.casefold() in {"-", "--", "n/a", "#div/0!"}:
        return None
    negative_parentheses = cleaned.startswith("(") and cleaned.endswith(")")
    if negative_parentheses:
        cleaned = cleaned[1:-1]
    sign = 1
    if cleaned.startswith(("-", "+")):
        sign = -1 if cleaned[0] == "-" else 1
        cleaned = cleaned[1:]
    if negative_parentheses:
        if sign < 0:
            raise ValueError("value has conflicting negative signs")
        sign = -1
    if len(cleaned) > 40 or not _DECIMAL_PATTERN.fullmatch(cleaned):
        raise ValueError("use a number with at most eight decimal places")
    try:
        number = Decimal(cleaned.replace(",", "")) * sign
    except InvalidOperation as error:
        raise ValueError("value must be numeric") from error
    if not number.is_finite() or abs(number) > Decimal("999999999999"):
        raise ValueError("value is outside the supported range")
    return number


def _parse_csv(content: bytes) -> list[ParsedInvestmentTransaction]:
    if not content:
        raise InvestmentCsvValidationError(["The selected CSV file is empty."])
    if len(content) > MAX_CSV_BYTES:
        raise InvestmentCsvValidationError(["CSV file exceeds the 10 MB limit."])
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InvestmentCsvValidationError(["CSV must be encoded as UTF-8."]) from error

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        raise InvestmentCsvValidationError(["CSV must include a header row."])
    headers = [_normalize_header(header or "") for header in reader.fieldnames]
    duplicates = sorted({header for header in headers if headers.count(header) > 1})
    if duplicates:
        raise InvestmentCsvValidationError(
            [f"CSV has duplicate columns after normalization: {', '.join(duplicates)}."]
        )
    missing_columns = sorted(_REQUIRED_COLUMNS - set(headers))
    if missing_columns:
        names = ", ".join(column.replace("_", " ") for column in missing_columns)
        raise InvestmentCsvValidationError([f"CSV is missing required columns: {names}."])
    try:
        raw_rows = list(reader)
    except csv.Error as error:
        raise InvestmentCsvValidationError([f"Could not parse CSV: {error}."]) from error
    if len(raw_rows) > MAX_CSV_ROWS:
        raise InvestmentCsvValidationError([f"CSV exceeds the {MAX_CSV_ROWS:,}-row limit."])

    transactions: list[ParsedInvestmentTransaction] = []
    errors: list[str] = []
    for row_number, raw_row in enumerate(raw_rows, start=2):
        if None in raw_row:
            errors.append(f"Row {row_number}: too many values for the header columns.")
            continue
        row = {
            headers[index]: (raw_row.get(reader.fieldnames[index]) or "").strip()
            for index in range(len(headers))
        }
        if not any(row.values()):
            continue
        row_errors: list[str] = []
        for column in _REQUIRED_COLUMNS - {"amount"}:
            if not row.get(column):
                row_errors.append(f"{column.replace('_', ' ')} is required")
        if not row.get("amount") and not is_zero_cash_action(row.get("action", "")):
            row_errors.append("amount is required unless this is a split or security transfer")
        if len(row.get("account", "")) > 160:
            row_errors.append("account must be 160 characters or fewer")
        if len(row.get("action", "")) > 160:
            row_errors.append("action must be 160 characters or fewer")
        if len(row.get("symbol", "")) > 40:
            row_errors.append("symbol must be 40 characters or fewer")
        if len(row.get("description", "")) > 2000:
            row_errors.append("description must be 2,000 characters or fewer")

        parsed_date: date | None = None
        quantity: Decimal | None = None
        price: Decimal | None = None
        fees_cents: int | None = None
        amount_cents: int | None = None
        if row.get("date"):
            try:
                parsed_date = _parse_date(row["date"])
            except ValueError as error:
                row_errors.append(f"date {error}")
        if row.get("quantity"):
            try:
                quantity = _parse_decimal(row["quantity"])
            except ValueError as error:
                row_errors.append(f"quantity {error}")
        if row.get("price"):
            try:
                price = _parse_decimal(row["price"])
                if price is not None and price < 0:
                    row_errors.append("price cannot be negative")
            except ValueError as error:
                row_errors.append(f"price {error}")
        if row.get("fees") and row["fees"] not in {"-", "--", "N/A", "n/a"}:
            try:
                fees_cents = _parse_money(row["fees"], signed=False)
            except ValueError as error:
                row_errors.append(f"fees & comm {error}")
        if row.get("amount"):
            try:
                amount_cents = _parse_money(row["amount"], signed=True)
            except ValueError as error:
                row_errors.append(f"amount {error}")
        elif is_zero_cash_action(row.get("action", "")):
            amount_cents = 0

        if row_errors:
            errors.append(f"Row {row_number}: {'; '.join(row_errors)}.")
        elif parsed_date is not None and amount_cents is not None:
            transactions.append(
                ParsedInvestmentTransaction(
                    transaction_date=parsed_date,
                    account=row["account"],
                    action=row["action"],
                    symbol=row.get("symbol") or None,
                    description=row.get("description", ""),
                    quantity=quantity,
                    price=price,
                    fees_cents=fees_cents,
                    amount_cents=amount_cents,
                )
            )
        if len(errors) >= MAX_REPORTED_ERRORS:
            errors.append(f"Stopped after {MAX_REPORTED_ERRORS} validation errors.")
            break
    if errors:
        raise InvestmentCsvValidationError(errors)
    if not transactions:
        raise InvestmentCsvValidationError(["CSV contains no investment transactions."])
    return transactions


def import_investments_csv(
    session: Session,
    content: bytes,
    filename: str,
    original_content: bytes | None = None,
) -> InvestmentCsvImportRead:
    if not filename.lower().endswith(".csv"):
        raise InvestmentCsvValidationError(["Please select a .csv file."])
    if len(filename) > 255:
        raise InvestmentCsvValidationError(["Filename must be 255 characters or fewer."])
    file_hash = hashlib.sha256(original_content if original_content is not None else content).hexdigest()
    if session.scalar(
        select(InvestmentCsvImport.id).where(InvestmentCsvImport.sha256 == file_hash)
    ) is not None:
        raise InvestmentCsvAlreadyImportedError(
            "This exact CSV file has already been imported. Choose a different file to avoid duplicate transactions."
        )

    transactions = _parse_csv(content)
    with session.begin_nested():
        for transaction in transactions:
            create_transaction_from_values(
                session,
                transaction_date=transaction.transaction_date,
                account=transaction.account,
                action=transaction.action,
                symbol=transaction.symbol,
                description=transaction.description,
                quantity=transaction.quantity,
                price=transaction.price,
                fees_cents=transaction.fees_cents,
                amount_cents=transaction.amount_cents,
            )
        session.add(
            InvestmentCsvImport(
                sha256=file_hash,
                filename=filename,
                rows_imported=len(transactions),
            )
        )
        session.flush()
    session.commit()
    return InvestmentCsvImportRead(filename=filename, rowsImported=len(transactions))
