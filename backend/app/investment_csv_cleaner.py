import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import io
import re


NORMALIZED_COLUMNS = (
    "Date",
    "Account",
    "Action",
    "Symbol",
    "Description",
    "Quantity",
    "Price",
    "Fees & Comm",
    "Amount",
)

STANDARD_ACTIONS = {
    "buy",
    "sell",
    "cash_income_dividend",
    "drip_dividend",
    "drip_buy",
    "transfer",
    "fee_tax",
    "split",
}

FIDELITY_FUND_TICKER_MAP = {
    "VG MS MIDCP IDX INST": "VMCIX",
    "VG MS SMCAP IDX INST": "VSCIX",
    "VANG INST INDEX PLUS": "VIIIX",
    "VANG TOT INTL STK IS": "VTSNX",
    "FID CONTRAFUND": "FCNTX",
}

_SCHWAB_ACTIONS = {
    "buy": "buy",
    "sell": "sell",
    "reinvest shares": "drip_buy",
    "reinvest dividend": "drip_dividend",
    "qual div reinvest": "drip_dividend",
    "qualified dividend": "cash_income_dividend",
    "cash dividend": "cash_income_dividend",
    "non-qualified div": "cash_income_dividend",
    "bank interest": "cash_income_dividend",
    "cash in lieu": "cash_income_dividend",
    "pr yr cash div": "cash_income_dividend",
    "special dividend": "cash_income_dividend",
    "moneylink transfer": "transfer",
    "moneylink return": "transfer",
    "funds received": "transfer",
    "journal": "transfer",
    "security transfer": "transfer",
    "foreign tax paid": "fee_tax",
    "adr mgmt fee": "fee_tax",
    "stock split": "split",
}

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%Y/%m/%d")
_SCHWAB_HEADERS = (
    "date",
    "action",
    "symbol",
    "description",
    "quantity",
    "price",
    "fees_comm",
    "amount",
)
_FIDELITY_HEADERS = ("run_date", "account", "account_number", "action", "symbol", "description")
_FEE_CENT = Decimal("0.01")
_NUMBER_PATTERN = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")


class InvestmentCsvCleaningError(ValueError):
    def __init__(self, message: str):
        self.errors = [message]
        super().__init__(message)


def _header_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")


def _row_dict(
    row: dict[str, str | list[str] | None],
    headers: list[str],
    *,
    allow_extra_values: bool = False,
) -> dict[str, str]:
    if None in row and not allow_extra_values:
        raise ValueError("too many values for the header columns")
    values: dict[str, str] = {}
    for header in headers:
        raw_value = row.get(header)
        if isinstance(raw_value, list):
            raise ValueError("too many values for the header columns")
        values[_header_key(header)] = (raw_value or "").strip()
    return values


def _is_valid_date(value: str) -> bool:
    for date_format in _DATE_FORMATS:
        try:
            if date_format == "%Y-%m-%d":
                date.fromisoformat(value.strip())
            else:
                datetime.strptime(value.strip(), date_format)
            return True
        except ValueError:
            continue
    return False


def _decimal_value(value: str, *, row_number: int, field: str) -> Decimal:
    cleaned = value.strip().replace("$", "").replace(" ", "")
    if not cleaned or cleaned in {"-", "--"}:
        return Decimal(0)
    sign = 1
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1]
        sign = -1
    elif cleaned.startswith(("-", "+")):
        sign = -1 if cleaned[0] == "-" else 1
        cleaned = cleaned[1:]
    if not _NUMBER_PATTERN.fullmatch(cleaned):
        raise InvestmentCsvCleaningError(
            f"Row {row_number}: {field} must be a valid number."
        )
    try:
        result = Decimal(cleaned.replace(",", "")) * sign
    except InvalidOperation as error:
        raise InvestmentCsvCleaningError(
            f"Row {row_number}: {field} must be a valid number."
        ) from error
    if not result.is_finite():
        raise InvestmentCsvCleaningError(
            f"Row {row_number}: {field} must be a finite number."
        )
    return result


def _decimal_cents(value: Decimal, *, row_number: int, field: str) -> Decimal:
    cents = value * 100
    if cents != cents.to_integral_value():
        raise InvestmentCsvCleaningError(
            f"Row {row_number}: {field} cannot have more than two decimal places."
        )
    return cents


def _combined_fees(row: dict[str, str], row_number: int) -> str:
    total_cents = Decimal(0)
    for key in ("commission", "fees"):
        value = row.get(key, "")
        if value and value.strip() not in {"-", "--"}:
            cents = _decimal_cents(
                _decimal_value(value, row_number=row_number, field=key),
                row_number=row_number,
                field=key,
            )
            total_cents += abs(cents)
    if total_cents == 0:
        return ""
    return f"{total_cents / 100:.2f}"


def _normalized_row(
    *,
    date_value: str,
    account: str,
    action: str,
    symbol: str = "",
    description: str = "",
    quantity: str = "",
    price: str = "",
    fees: str = "",
    amount: str = "",
) -> dict[str, str]:
    return {
        "Date": date_value,
        "Account": account,
        "Action": action,
        "Symbol": symbol,
        "Description": description,
        "Quantity": quantity,
        "Price": price,
        "Fees & Comm": fees,
        "Amount": amount,
    }


def _write_rows(rows: list[dict[str, str]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=NORMALIZED_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _clean_schwab(
    reader: csv.DictReader,
    headers: list[str],
    default_account: str | None,
) -> bytes:
    account = (default_account or "").strip() or "Taxable Brokerage"
    cleaned_rows: list[dict[str, str]] = []
    try:
        for row_number, raw_row in enumerate(reader, start=2):
            if not any(raw_row.values()):
                continue
            try:
                row = _row_dict(raw_row, headers)
            except ValueError as error:
                raise InvestmentCsvCleaningError(
                    f"Row {row_number}: {error}."
                ) from error
            if not any(row.values()):
                continue
            action = row.get("action", "")
            normalized_action = _SCHWAB_ACTIONS.get(action.casefold())
            if normalized_action is None:
                raise InvestmentCsvCleaningError(
                    f"Row {row_number}: unrecognized Schwab action '{action}'."
                )
            cleaned_rows.append(
                _normalized_row(
                    date_value=row.get("date", ""),
                    account=account,
                    action=normalized_action,
                    symbol=row.get("symbol", ""),
                    description=row.get("description", ""),
                    quantity=row.get("quantity", ""),
                    price=row.get("price", ""),
                    fees=row.get("fees_comm", ""),
                    amount=(
                        row.get("amount", "") or "0"
                        if action.casefold() == "security transfer"
                        else row.get("amount", "")
                    ),
                )
            )
    except csv.Error as error:
        raise InvestmentCsvCleaningError(f"Could not parse Schwab CSV: {error}.") from error
    return _write_rows(cleaned_rows)


def _is_fidelity_data_row(row: dict[str, str]) -> bool:
    return bool(row.get("account")) and _is_valid_date(row.get("run_date", ""))


def _fidelity_reinvestment_keys(rows: list[tuple[int, dict[str, str]]]) -> set[tuple[str, str, str]]:
    keys: set[tuple[str, str, str]] = set()
    for _, row in rows:
        if not _is_fidelity_data_row(row):
            continue
        if row.get("action", "").strip().casefold().startswith("reinvestment"):
            parsed_date = _parse_date(row["run_date"])
            keys.add((parsed_date.isoformat(), row["account"].casefold(), row.get("symbol", "").casefold()))
    return keys


def _parse_date(value: str) -> date:
    cleaned = value.strip()
    for date_format in _DATE_FORMATS:
        try:
            if date_format == "%Y-%m-%d":
                return date.fromisoformat(cleaned)
            return datetime.strptime(cleaned, date_format).date()
        except ValueError:
            continue
    raise ValueError(f"invalid date '{value}'")


def _fidelity_symbol(row: dict[str, str]) -> str:
    symbol = row.get("symbol", "").strip()
    if symbol:
        return symbol
    description_key = " ".join(row.get("description", "").upper().split())
    return FIDELITY_FUND_TICKER_MAP.get(description_key, "")


def _clean_fidelity(reader: csv.DictReader, headers: list[str]) -> bytes:
    try:
        fidelity_rows: list[tuple[int, dict[str, str]]] = []
        for row_number, raw_row in enumerate(reader, start=2):
            if not any(raw_row.values()):
                continue
            row = _row_dict(raw_row, headers, allow_extra_values=True)
            if not _is_fidelity_data_row(row):
                continue
            if None in raw_row:
                raise InvestmentCsvCleaningError(
                    f"Row {row_number}: too many values for the header columns."
                )
            fidelity_rows.append((row_number, row))
    except (csv.Error, ValueError) as error:
        if isinstance(error, InvestmentCsvCleaningError):
            raise
        raise InvestmentCsvCleaningError(f"Could not parse Fidelity CSV: {error}.") from error

    reinvestment_keys = _fidelity_reinvestment_keys(fidelity_rows)
    cleaned_rows: list[dict[str, str]] = []
    for row_number, row in fidelity_rows:
        if not _is_fidelity_data_row(row):
            continue

        action = row.get("action", "").strip()
        normalized_action = action.casefold()
        symbol = _fidelity_symbol(row)
        description = row.get("description", "")
        quantity = row.get("quantity", "")
        amount = row.get("amount", "")
        price = row.get("price", "")
        fees = _combined_fees(row, row_number)
        account = row["account"]
        date_value = row["run_date"]

        if normalized_action in {"contributions", "dividend"}:
            numeric_quantity = _decimal_value(quantity, row_number=row_number, field="quantity")
            numeric_amount = _decimal_value(amount, row_number=row_number, field="amount")
            if numeric_quantity <= 0 or numeric_amount <= 0:
                raise InvestmentCsvCleaningError(
                    f"Row {row_number}: '{action}' requires positive quantity and amount."
                )
            _decimal_cents(numeric_amount, row_number=row_number, field="amount")
            if not price:
                price = f"{(numeric_amount / numeric_quantity).quantize(_FEE_CENT):.2f}"
            amount_value = f"{numeric_amount:.2f}"
            if normalized_action == "contributions":
                cleaned_rows.extend(
                    (
                        _normalized_row(
                            date_value=date_value,
                            account=account,
                            action="transfer",
                            quantity="0",
                            amount=amount_value,
                        ),
                        _normalized_row(
                            date_value=date_value,
                            account=account,
                            action="buy",
                            symbol=symbol,
                            description=description,
                            quantity=quantity,
                            price=price,
                            fees=fees,
                            amount=f"-{amount_value}",
                        ),
                    )
                )
            else:
                cleaned_rows.extend(
                    (
                        _normalized_row(
                            date_value=date_value,
                            account=account,
                            action="drip_dividend",
                            symbol=symbol,
                            description=description,
                            quantity="0",
                            amount=amount_value,
                        ),
                        _normalized_row(
                            date_value=date_value,
                            account=account,
                            action="drip_buy",
                            symbol=symbol,
                            description=description,
                            quantity=quantity,
                            price=price,
                            fees=fees,
                            amount=f"-{amount_value}",
                        ),
                    )
                )
            continue

        if normalized_action.startswith("you bought"):
            normalized_action = "buy"
        elif normalized_action.startswith("you sold"):
            normalized_action = "sell"
        elif normalized_action.startswith("reinvestment"):
            normalized_action = "drip_buy"
        elif normalized_action.startswith("cash contribution"):
            normalized_action = "transfer"
        elif normalized_action.startswith("dividend received"):
            pairing_key = (
                _parse_date(date_value).isoformat(),
                account.casefold(),
                row.get("symbol", "").casefold(),
            )
            normalized_action = (
                "drip_dividend"
                if pairing_key in reinvestment_keys
                else "cash_income_dividend"
            )
        else:
            raise InvestmentCsvCleaningError(
                f"Row {row_number}: unrecognized Fidelity action '{action}'."
            )

        cleaned_rows.append(
            _normalized_row(
                date_value=date_value,
                account=account,
                action=normalized_action,
                symbol=symbol,
                description=description,
                quantity=quantity,
                price=price,
                fees=fees,
                amount=amount,
            )
        )
    return _write_rows(cleaned_rows)


def clean_investment_csv(content: bytes, default_account: str | None = None) -> bytes:
    if not content:
        return content
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        return content
    headers = [_header_key(header or "") for header in reader.fieldnames]

    if {"date", "account", "action"} <= set(headers):
        action_header = reader.fieldnames[headers.index("action")]
        try:
            actions_are_standard = all(
                not (row.get(action_header) or "").strip()
                or (row.get(action_header) or "").strip() in STANDARD_ACTIONS
                for row in reader
            )
        except csv.Error:
            return content
        if actions_are_standard:
            return content
        # Leave legacy cleaned-layout action labels to the existing parser.
        return content
    if tuple(headers) == _SCHWAB_HEADERS:
        return _clean_schwab(reader, reader.fieldnames, default_account)
    if tuple(headers[:len(_FIDELITY_HEADERS)]) == _FIDELITY_HEADERS:
        return _clean_fidelity(reader, reader.fieldnames)
    return content
