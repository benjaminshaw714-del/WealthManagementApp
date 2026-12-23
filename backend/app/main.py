from contextlib import asynccontextmanager
from calendar import month_abbr
import logging
from typing import Annotated

from datetime import date

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import InvestmentTransaction
from .database import (
    Base,
    DEMO_MODE,
    SessionLocal,
    engine,
    get_session,
    migrate_estimated_columns,
    migrate_monthly_records_table,
)
from .demo_data import has_transactions, seed_demo_data
from .expense_import import (
    MAX_CSV_BYTES,
    CsvAlreadyImportedError,
    CsvImportValidationError,
    import_expenses_csv,
)
from .expense_service import (
    create_expense,
    create_expense_category,
    create_expense_subcategory,
    list_expense_categories,
    list_expenses,
    seed_expense_categories,
    update_expense,
    update_expense_category,
    update_expense_subcategory,
)
from .investment_import import (
    MAX_CSV_BYTES as MAX_INVESTMENT_CSV_BYTES,
    InvestmentCsvAlreadyImportedError,
    InvestmentCsvValidationError,
    import_investments_csv,
)
from .investment_csv_cleaner import InvestmentCsvCleaningError, clean_investment_csv
from .investment_service import (
    create_investment_transaction,
    get_investment_options,
    list_investment_transactions,
)
from .income_service import (
    create_income,
    forecast_income,
    list_income_categories,
    list_incomes,
    update_income,
)
from .tax_service import (
    create_tax,
    forecast_taxes,
    list_tax_categories,
    list_taxes,
    update_tax,
)
from .portfolio_service import get_investment_portfolio
from .schemas import (
    AppConfigRead,
    ExpenseCategoryCreate,
    ExpenseCategoryRead,
    ExpenseCategoryUpdate,
    ExpenseCreate,
    ExpenseCsvImportRead,
    ExpenseRead,
    ExpenseSubcategoryCreate,
    ExpenseSubcategoryRead,
    ExpenseSubcategoryUpdate,
    ExpenseUpdate,
    InvestmentCsvImportRead,
    InvestmentOptionsRead,
    InvestmentPortfolioRead,
    InvestmentTransactionCreate,
    InvestmentTransactionRead,
    IncomeCreate,
    IncomeRead,
    IncomeUpdate,
    TaxCreate,
    TaxRead,
    TaxUpdate,
    ForecastRequest,
    ForecastResult,
    TransactionCreateResult,
    WealthHistoryPoint,
    WealthSummary,
    PeriodOption,
)
from .service import (
    get_period_options,
    get_investment_gain_loss_by_month,
    get_wealth_history,
    get_wealth_summary,
    latest_financial_date,
    compare_wealth_summaries,
)
from .period_filter import resolve_period

_LOGGER = logging.getLogger(__name__)


def _overview_portfolio(
    session: Session,
    period: str,
    year: str | None,
    month: str | None,
):
    resolved_year, resolved_month = resolve_period(period, year, month)
    if resolved_year == "ytd":
        latest_date = latest_financial_date(session)
        resolved_year = str(latest_date.year) if latest_date is not None else "all"
        resolved_month = "all"

    has_portfolio_transactions = session.scalar(
        select(InvestmentTransaction.id)
        .where(
            InvestmentTransaction.symbol.is_not(None),
            InvestmentTransaction.quantity.is_not(None),
        )
        .limit(1)
    )
    if has_portfolio_transactions is None:
        return None, None

    def warning_for_unpriced(portfolio: InvestmentPortfolioRead) -> str | None:
        if not portfolio.unpricedSymbols:
            return None
        symbols = ", ".join(portfolio.unpricedSymbols)
        return (
            f"Yahoo Finance prices are unavailable for {symbols}; unpriced holdings "
            "are omitted from market value while their dividends and fees remain included."
        )

    try:
        if resolved_year == "all" and resolved_month != "all":
            portfolio = get_investment_portfolio(
                session,
                None,
                None,
                None,
                year="all",
                month="all",
            )
            monthly_gain_loss = get_investment_gain_loss_by_month(
                session,
                portfolio.history,
                set(portfolio.unpricedSymbols),
            )
            comparison_points = [
                point
                for point in portfolio.history
                if point.date.month == int(resolved_month)
            ]
            comparison_portfolio = portfolio.model_copy(
                update={
                    "currentValueCents": (
                        comparison_points[-1].valueCents if comparison_points else 0
                    ),
                    "totalGainLossCents": sum(
                        amount_cents
                        for month, amount_cents in monthly_gain_loss.items()
                        if month.month == int(resolved_month)
                    ),
                }
            )
            return comparison_portfolio, warning_for_unpriced(portfolio)

        portfolio = get_investment_portfolio(
            session,
            None,
            None,
            None,
            year=resolved_year,
            month=resolved_month,
        )
        return portfolio, warning_for_unpriced(portfolio)
    except (OSError, RuntimeError, ValueError) as error:
        warning = (
            "Investment market valuation is unavailable; investment gain/loss "
            "includes dividends and fees only."
        )
        _LOGGER.warning("%s %s", warning, error)
        return None, warning


@asynccontextmanager
async def lifespan(_: FastAPI):
    migrate_monthly_records_table(engine)
    Base.metadata.create_all(bind=engine)
    migrate_estimated_columns(engine)
    with SessionLocal() as session:
        seed_expense_categories(session)
        if DEMO_MODE and not has_transactions(session):
            seed_demo_data(session)
    yield


app = FastAPI(title="Wealth Management API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "PATCH", "PUT"],
    allow_headers=["*"],
)


@app.get("/api/app-config", response_model=AppConfigRead)
def app_config() -> AppConfigRead:
    return AppConfigRead(demoMode=DEMO_MODE)


@app.get("/api/wealth-summary", response_model=WealthSummary)
def wealth_summary(
    period: Annotated[
        str,
        Query(pattern=r"^(all|ytd|\d{4}|\d{4}-(0[1-9]|1[0-2]))$"),
    ] = "all",
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    include_estimated: bool = True,
    session: Session = Depends(get_session),
) -> WealthSummary:
    portfolio, warning = _overview_portfolio(session, period, year, month)
    summary = get_wealth_summary(
        session,
        period,
        include_estimated,
        year,
        month,
        portfolio=portfolio,
        investment_data_warning=warning,
    )
    resolved_year, resolved_month = resolve_period(period, year, month)
    if not resolved_year.isdigit() or int(resolved_year) <= 1:
        return summary

    previous_year = str(int(resolved_year) - 1)
    previous_portfolio, _previous_warning = _overview_portfolio(
        session,
        "all",
        previous_year,
        resolved_month,
    )
    previous_summary = get_wealth_summary(
        session,
        "all",
        include_estimated,
        previous_year,
        resolved_month,
        portfolio=previous_portfolio,
    )
    comparison_label = (
        f"vs {previous_year}"
        if resolved_month == "all"
        else f"vs {month_abbr[int(resolved_month)]} {previous_year}"
    )
    comparison = compare_wealth_summaries(summary, previous_summary, comparison_label)
    return summary.model_copy(update={"previousPeriodComparison": comparison})


@app.get("/api/wealth-history", response_model=list[WealthHistoryPoint])
def wealth_history(
    period: Annotated[
        str,
        Query(pattern=r"^(all|ytd|\d{4}|\d{4}-(0[1-9]|1[0-2]))$"),
    ] = "all",
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    include_estimated: bool = True,
    session: Session = Depends(get_session),
) -> list[WealthHistoryPoint]:
    portfolio, _warning = _overview_portfolio(session, "all", "all", "all")
    return get_wealth_history(
        session,
        period,
        include_estimated,
        year,
        month,
        portfolio_history=portfolio.history if portfolio is not None else None,
        unpriced_symbols=(
            set(portfolio.unpricedSymbols) if portfolio is not None else None
        ),
    )


@app.get("/api/period-options", response_model=list[PeriodOption])
def period_options(
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    session: Session = Depends(get_session),
) -> list[PeriodOption]:
    del year, month
    return get_period_options(session)


@app.get("/api/expense-categories", response_model=list[ExpenseCategoryRead])
def expense_categories(session: Session = Depends(get_session)) -> list[ExpenseCategoryRead]:
    return list_expense_categories(session)


@app.post(
    "/api/expense-categories",
    response_model=ExpenseCategoryRead,
    status_code=status.HTTP_201_CREATED,
)
def add_expense_category(
    payload: ExpenseCategoryCreate,
    session: Session = Depends(get_session),
) -> ExpenseCategoryRead:
    try:
        return create_expense_category(session, payload.name)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@app.patch("/api/expense-categories/{category_id}", response_model=ExpenseCategoryRead)
def edit_expense_category(
    category_id: int,
    payload: ExpenseCategoryUpdate,
    session: Session = Depends(get_session),
) -> ExpenseCategoryRead:
    try:
        return update_expense_category(session, category_id, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@app.post(
    "/api/expense-categories/{category_id}/subcategories",
    response_model=ExpenseSubcategoryRead,
    status_code=status.HTTP_201_CREATED,
)
def add_expense_subcategory(
    category_id: int,
    payload: ExpenseSubcategoryCreate,
    session: Session = Depends(get_session),
) -> ExpenseSubcategoryRead:
    try:
        return create_expense_subcategory(session, category_id, payload.name)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@app.patch(
    "/api/expense-subcategories/{subcategory_id}",
    response_model=ExpenseSubcategoryRead,
)
def edit_expense_subcategory(
    subcategory_id: int,
    payload: ExpenseSubcategoryUpdate,
    session: Session = Depends(get_session),
) -> ExpenseSubcategoryRead:
    try:
        return update_expense_subcategory(session, subcategory_id, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@app.get("/api/expenses", response_model=list[ExpenseRead])
def expenses(
    start_date: date | None = None,
    end_date: date | None = None,
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    limit: int = Query(default=100, ge=1, le=25_000),
    session: Session = Depends(get_session),
) -> list[ExpenseRead]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    return list_expenses(session, start_date, end_date, limit, year, month)


@app.post(
    "/api/expenses",
    response_model=ExpenseRead | list[ExpenseRead],
    status_code=status.HTTP_201_CREATED,
)
def add_expense(
    payload: ExpenseCreate,
    session: Session = Depends(get_session),
) -> ExpenseRead | list[ExpenseRead]:
    try:
        return create_expense(session, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@app.get("/api/income-categories", response_model=list[str])
def income_categories(session: Session = Depends(get_session)) -> list[str]:
    return list_income_categories(session)


@app.get("/api/incomes", response_model=list[IncomeRead])
def incomes(
    start_date: date | None = None,
    end_date: date | None = None,
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    limit: int = Query(default=100, ge=1, le=25_000),
    session: Session = Depends(get_session),
) -> list[IncomeRead]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    return list_incomes(session, start_date, end_date, limit, year, month)


@app.post(
    "/api/incomes",
    response_model=TransactionCreateResult,
    status_code=status.HTTP_201_CREATED,
)
def add_income(
    payload: IncomeCreate,
    session: Session = Depends(get_session),
) -> TransactionCreateResult:
    try:
        records, replaced_count = create_income(session, payload)
        return TransactionCreateResult(records=records, replaced_count=replaced_count)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@app.post("/api/incomes/forecast", response_model=ForecastResult)
def forecast_income_from_prior_year(
    payload: ForecastRequest,
    session: Session = Depends(get_session),
) -> ForecastResult:
    try:
        created_count, replaced_count = forecast_income(
            session,
            payload.source_year,
            payload.target_year,
            payload.adjustment_percent,
            payload.replace_existing_estimates,
        )
        return ForecastResult(
            created_count=created_count,
            replaced_count=replaced_count,
        )
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@app.put("/api/incomes/{income_id}", response_model=IncomeRead)
def edit_income(
    income_id: int,
    payload: IncomeUpdate,
    session: Session = Depends(get_session),
) -> IncomeRead:
    try:
        return update_income(session, income_id, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@app.get("/api/taxes", response_model=list[TaxRead])
def taxes(
    start_date: date | None = None,
    end_date: date | None = None,
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    limit: int = Query(default=100, ge=1, le=25_000),
    session: Session = Depends(get_session),
) -> list[TaxRead]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    return list_taxes(session, start_date, end_date, limit, year, month)


@app.get("/api/tax-categories", response_model=list[str])
def tax_categories(session: Session = Depends(get_session)) -> list[str]:
    return list_tax_categories(session)


@app.post(
    "/api/taxes",
    response_model=TransactionCreateResult,
    status_code=status.HTTP_201_CREATED,
)
def add_tax(
    payload: TaxCreate,
    session: Session = Depends(get_session),
) -> TransactionCreateResult:
    try:
        records, replaced_count = create_tax(session, payload)
        return TransactionCreateResult(records=records, replaced_count=replaced_count)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@app.post("/api/taxes/forecast", response_model=ForecastResult)
def forecast_taxes_from_prior_year(
    payload: ForecastRequest,
    session: Session = Depends(get_session),
) -> ForecastResult:
    try:
        created_count, replaced_count = forecast_taxes(
            session,
            payload.source_year,
            payload.target_year,
            payload.adjustment_percent,
            payload.replace_existing_estimates,
        )
        return ForecastResult(
            created_count=created_count,
            replaced_count=replaced_count,
        )
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@app.put("/api/taxes/{tax_id}", response_model=TaxRead)
def edit_tax(
    tax_id: int,
    payload: TaxUpdate,
    session: Session = Depends(get_session),
) -> TaxRead:
    try:
        return update_tax(session, tax_id, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@app.put("/api/expenses/{expense_id}", response_model=ExpenseRead)
def edit_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    session: Session = Depends(get_session),
) -> ExpenseRead:
    try:
        return update_expense(session, expense_id, payload)
    except LookupError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@app.get("/api/investment-options", response_model=InvestmentOptionsRead)
def investment_options(session: Session = Depends(get_session)) -> InvestmentOptionsRead:
    return get_investment_options(session)


@app.get("/api/investments", response_model=list[InvestmentTransactionRead])
def investments(
    start_date: date | None = None,
    end_date: date | None = None,
    account: str | None = None,
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    limit: int = Query(default=25_000, ge=1, le=25_000),
    session: Session = Depends(get_session),
) -> list[InvestmentTransactionRead]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    return list_investment_transactions(
        session, start_date, end_date, account, limit, year, month
    )


@app.get("/api/investment-portfolio", response_model=InvestmentPortfolioRead)
def investment_portfolio(
    start_date: date | None = None,
    end_date: date | None = None,
    account: str | None = None,
    year: Annotated[str | None, Query(pattern=r"^(all|\d{4})$")] = None,
    month: Annotated[str | None, Query(pattern=r"^(all|(0[1-9]|1[0-2]))$")] = None,
    session: Session = Depends(get_session),
) -> InvestmentPortfolioRead:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    try:
        return get_investment_portfolio(
            session,
            start_date,
            end_date,
            account,
            year=year,
            month=month,
        )
    except (OSError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not retrieve historical prices from Yahoo Finance: {error}",
        ) from error


@app.post(
    "/api/investments",
    response_model=InvestmentTransactionRead,
    status_code=status.HTTP_201_CREATED,
)
def add_investment(
    payload: InvestmentTransactionCreate,
    session: Session = Depends(get_session),
) -> InvestmentTransactionRead:
    return create_investment_transaction(session, payload)


@app.post(
    "/api/investments/import",
    response_model=InvestmentCsvImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_investments(
    file: UploadFile = File(...),
    default_account: Annotated[str | None, Form()] = None,
    session: Session = Depends(get_session),
) -> InvestmentCsvImportRead:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A CSV filename is required.",
        )
    content = await file.read(MAX_INVESTMENT_CSV_BYTES + 1)
    if len(content) > MAX_INVESTMENT_CSV_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="CSV file exceeds the 10 MB limit.",
        )
    try:
        cleaned_content = clean_investment_csv(content, default_account)
        return import_investments_csv(
            session,
            cleaned_content,
            file.filename,
            original_content=content,
        )
    except InvestmentCsvCleaningError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=error.errors,
        ) from error
    except InvestmentCsvValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=error.errors,
        ) from error
    except InvestmentCsvAlreadyImportedError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@app.post(
    "/api/expenses/import",
    response_model=ExpenseCsvImportRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_expenses(
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> ExpenseCsvImportRead:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A CSV filename is required.",
        )
    content = await file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="CSV file exceeds the 10 MB limit.",
        )
    try:
        return import_expenses_csv(session, content, file.filename)
    except CsvImportValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=error.errors,
        ) from error
    except CsvAlreadyImportedError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
