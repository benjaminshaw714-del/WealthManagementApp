from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .period_filter import apply_period_filter, resolve_period
from .models import (
    Expense,
    ExpenseCategory,
    ExpenseSubcategory,
    IncomeTransaction,
    InvestmentTransaction,
    TaxTransaction,
)
from .portfolio_service import normalize_yahoo_ticker
from .schemas import (
    CategoryAmount,
    InvestmentPortfolioHistoryPoint,
    InvestmentPortfolioRead,
    PeriodOption,
    WealthHistoryPoint,
    WealthSummaryComparison,
    WealthSummary,
)


def latest_financial_date(session: Session) -> date | None:
    latest_expense = session.scalar(
        select(Expense.expense_date).order_by(Expense.expense_date.desc()).limit(1)
    )
    latest_income = session.scalar(
        select(IncomeTransaction.date).order_by(IncomeTransaction.date.desc()).limit(1)
    )
    latest_investment = session.scalar(
        select(InvestmentTransaction.transaction_date)
        .order_by(InvestmentTransaction.transaction_date.desc())
        .limit(1)
    )
    latest_tax = session.scalar(
        select(TaxTransaction.date).order_by(TaxTransaction.date.desc()).limit(1)
    )
    dates = [
        value
        for value in (latest_expense, latest_income, latest_investment, latest_tax)
        if value is not None
    ]
    return max(dates) if dates else None


def get_period_options(session: Session) -> list[PeriodOption]:
    expense_dates = session.scalars(select(Expense.expense_date).distinct()).all()
    income_dates = session.scalars(select(IncomeTransaction.date).distinct()).all()
    investment_dates = session.scalars(
        select(InvestmentTransaction.transaction_date).distinct()
    ).all()
    tax_dates = session.scalars(select(TaxTransaction.date).distinct()).all()
    latest_date = latest_financial_date(session)
    months = sorted(
        {
            date(value.year, value.month, 1)
            for value in (*expense_dates, *income_dates, *investment_dates, *tax_dates)
        },
        reverse=True,
    )
    years = sorted({value.year for value in months}, reverse=True)

    options = [PeriodOption(id="all", label="All time", kind="all")]
    if latest_date is not None:
        options.append(
            PeriodOption(
                id="ytd",
                label=f"Year to date ({latest_date.year})",
                kind="year_to_date",
            )
        )
    options.extend(
        PeriodOption(id=str(year), label=str(year), kind="year")
        for year in years
    )
    options.extend(
        PeriodOption(
            id=month.strftime("%Y-%m"),
            label=month.strftime("%B %Y"),
            kind="month",
        )
        for month in months
    )
    return options


def _expense_statement(period: str, year: str | None = None, month: str | None = None):
    statement = (
        select(Expense, ExpenseCategory.name)
        .join(ExpenseSubcategory, Expense.subcategory_id == ExpenseSubcategory.id)
        .join(ExpenseCategory, ExpenseSubcategory.category_id == ExpenseCategory.id)
        .order_by(Expense.expense_date, Expense.id)
    )
    if year is None and month is None:
        year, month = resolve_period(period, None, None)
    if year == "all" and month == "all":
        return statement
    return apply_period_filter(statement, Expense.expense_date, year, month)


def _income_statement(
    period: str,
    include_estimated: bool = True,
    year: str | None = None,
    month: str | None = None,
):
    statement = select(IncomeTransaction).order_by(IncomeTransaction.date, IncomeTransaction.id)
    if not include_estimated:
        statement = statement.where(IncomeTransaction.is_estimated.is_(False))
    if year is None and month is None:
        year, month = resolve_period(period, None, None)
    if year == "all" and month == "all":
        return statement
    return apply_period_filter(statement, IncomeTransaction.date, year, month)


def _tax_statement(
    period: str,
    include_estimated: bool = True,
    year: str | None = None,
    month: str | None = None,
):
    statement = select(TaxTransaction).order_by(TaxTransaction.date, TaxTransaction.id)
    if not include_estimated:
        statement = statement.where(TaxTransaction.is_estimated.is_(False))
    if year is None and month is None:
        year, month = resolve_period(period, None, None)
    if year == "all" and month == "all":
        return statement
    return apply_period_filter(statement, TaxTransaction.date, year, month)


def _investment_statement(period: str, year: str | None = None, month: str | None = None):
    statement = select(InvestmentTransaction).order_by(
        InvestmentTransaction.transaction_date,
        InvestmentTransaction.id,
    )
    if year is None and month is None:
        year, month = resolve_period(period, None, None)
    if year == "all" and month == "all":
        return statement
    return apply_period_filter(statement, InvestmentTransaction.transaction_date, year, month)


def get_wealth_summary(
    session: Session,
    period: str = "all",
    include_estimated: bool = True,
    year: str | None = None,
    month: str | None = None,
    portfolio: InvestmentPortfolioRead | None = None,
    investment_data_warning: str | None = None,
) -> WealthSummary:
    year, month = resolve_period(period, year, month)
    if year == "ytd":
        latest_date = latest_financial_date(session)
        year = str(latest_date.year) if latest_date is not None else "all"
        month = "all"

    investment_gain_loss_cents = 0

    income_totals: dict[str, int] = {}
    expense_totals: dict[str, int] = {}
    tax_totals: dict[str, int] = {}
    investment_totals: dict[str, int] = {}
    investment_contributions_cents = 0
    investment_withdrawals_cents = 0
    investment_cash_generation_cents = 0
    includes_estimated_data = False
    for expense, category in session.execute(_expense_statement(period, year, month)):
        expense_totals[category] = expense_totals.get(category, 0) + expense.amount_cents
    for transaction in session.scalars(_income_statement(period, include_estimated, year, month)):
        income_totals[transaction.category] = (
            income_totals.get(transaction.category, 0) + transaction.amount_cents
        )
        includes_estimated_data = includes_estimated_data or transaction.is_estimated
    for transaction in session.scalars(_tax_statement(period, include_estimated, year, month)):
        tax_totals[transaction.category] = (
            tax_totals.get(transaction.category, 0) + transaction.amount_cents
        )
        includes_estimated_data = includes_estimated_data or transaction.is_estimated
    for transaction in session.scalars(_investment_statement(period, year, month)):
        action = transaction.action.strip().casefold()
        if action == "transfer":
            if transaction.amount_cents > 0:
                investment_contributions_cents += transaction.amount_cents
                investment_totals[transaction.account] = (
                    investment_totals.get(transaction.account, 0)
                    + transaction.amount_cents
                )
            elif transaction.amount_cents < 0:
                investment_withdrawals_cents += abs(transaction.amount_cents)
        elif action in {"cash_income_dividend", "drip_dividend"}:
            investment_cash_generation_cents += transaction.amount_cents
        elif action == "fee_tax":
            investment_cash_generation_cents -= abs(transaction.amount_cents)

    income = [
        CategoryAmount(category=category, amountCents=amount)
        for category, amount in income_totals.items()
    ]
    expenses = [
        CategoryAmount(category=category, amountCents=amount)
        for category, amount in expense_totals.items()
    ]
    taxes = [
        CategoryAmount(category=category, amountCents=amount)
        for category, amount in tax_totals.items()
    ]
    investments = [
        CategoryAmount(category=category, amountCents=amount)
        for category, amount in investment_totals.items()
    ]
    income_cents = sum(item.amountCents for item in income)
    expense_cents = sum(item.amountCents for item in expenses)
    tax_cents = sum(item.amountCents for item in taxes)
    investment_cents = investment_contributions_cents
    portfolio_value_cents = portfolio.currentValueCents if portfolio is not None else 0
    investment_gain_loss_cents = (
        portfolio.totalGainLossCents
        if portfolio is not None
        else investment_cash_generation_cents
    )
    retained_cents = (
        income_cents
        - expense_cents
        - tax_cents
        - investment_contributions_cents
        + investment_withdrawals_cents
    )
    funding_gap_cents = max(
        0,
        expense_cents
        + tax_cents
        + investment_contributions_cents
        - income_cents
        - investment_withdrawals_cents,
    )
    savings_rate_percent = (
        investment_contributions_cents / income_cents * 100
        if income_cents > 0
        else None
    )
    effective_tax_rate_percent = (
        tax_cents / income_cents * 100 if income_cents > 0 else None
    )

    return WealthSummary(
        income=income,
        expenses=expenses,
        taxes=taxes,
        investments=investments,
        incomeCents=income_cents,
        expenseCents=expense_cents,
        taxCents=tax_cents,
        investmentCents=investment_cents,
        investmentContributionsCents=investment_contributions_cents,
        investmentWithdrawalsCents=investment_withdrawals_cents,
        portfolioValueCents=portfolio_value_cents,
        investmentGainLossCents=investment_gain_loss_cents,
        retainedCents=retained_cents,
        fundingGapCents=funding_gap_cents,
        wealthCents=(
            income_cents - expense_cents - tax_cents + investment_gain_loss_cents
        ),
        savingsRatePercent=savings_rate_percent,
        effectiveTaxRatePercent=effective_tax_rate_percent,
        previousPeriodComparison=None,
        includesEstimatedData=includes_estimated_data,
        investmentDataWarning=investment_data_warning,
    )


def compare_wealth_summaries(
    current: WealthSummary,
    previous: WealthSummary,
    comparison_label: str,
) -> WealthSummaryComparison:
    def percent_delta(current_value: int, previous_value: int) -> float | None:
        if previous_value == 0:
            return None
        return (current_value - previous_value) / abs(previous_value) * 100

    def points_delta(current_rate: float | None, previous_rate: float | None) -> float | None:
        if current_rate is None or previous_rate is None:
            return None
        return current_rate - previous_rate

    return WealthSummaryComparison(
        comparisonLabel=comparison_label,
        incomeDeltaPercent=percent_delta(current.incomeCents, previous.incomeCents),
        expenseDeltaPercent=percent_delta(current.expenseCents, previous.expenseCents),
        taxDeltaPercent=percent_delta(current.taxCents, previous.taxCents),
        wealthDeltaPercent=percent_delta(current.wealthCents, previous.wealthCents),
        savingsRateDeltaPoints=points_delta(
            current.savingsRatePercent,
            previous.savingsRatePercent,
        ),
        effectiveTaxRateDeltaPoints=points_delta(
            current.effectiveTaxRatePercent,
            previous.effectiveTaxRatePercent,
        ),
    )


def get_investment_gain_loss_by_month(
    session: Session,
    portfolio_history: list[InvestmentPortfolioHistoryPoint],
    unpriced_symbols: set[str] | None = None,
) -> dict[date, int]:
    unpriced_symbols = unpriced_symbols or set()
    cash_flows_by_month: dict[date, int] = {}
    statement = _investment_statement("all")
    if portfolio_history:
        as_of = max(point.date for point in portfolio_history)
        statement = statement.where(InvestmentTransaction.transaction_date <= as_of)
    for transaction in session.scalars(statement):
        action = transaction.action.strip().casefold()
        if action in {"transfer", "security transfer"}:
            continue
        if action in {"buy", "drip_buy", "sell"}:
            symbol = normalize_yahoo_ticker(transaction.symbol or "")
            if not transaction.symbol or symbol in unpriced_symbols:
                continue
        elif action not in {"cash_income_dividend", "drip_dividend", "fee_tax"}:
            continue
        month = transaction.transaction_date.replace(day=1)
        amount_cents = (
            -abs(transaction.amount_cents)
            if action == "fee_tax"
            else transaction.amount_cents
        )
        cash_flows_by_month[month] = cash_flows_by_month.get(month, 0) + amount_cents

    month_end_values: dict[date, int] = {}
    for point in sorted(portfolio_history, key=lambda item: item.date):
        month = point.date.replace(day=1)
        month_end_values[month] = point.valueCents

    months = sorted(set(cash_flows_by_month) | set(month_end_values))
    if not months:
        return {}
    previous_value = max(
        (
            point.valueCents
            for point in portfolio_history
            if point.date < months[0]
        ),
        default=0,
    )
    gain_loss_by_month: dict[date, int] = {}
    for month in months:
        current_value = month_end_values.get(month, previous_value)
        gain_loss_by_month[month] = (
            current_value
            - previous_value
            + cash_flows_by_month.get(month, 0)
        )
        previous_value = current_value
    return gain_loss_by_month


def get_wealth_history(
    session: Session,
    period: str = "all",
    include_estimated: bool = True,
    year: str | None = None,
    month: str | None = None,
    portfolio_history: list[InvestmentPortfolioHistoryPoint] | None = None,
    unpriced_symbols: set[str] | None = None,
) -> list[WealthHistoryPoint]:
    year, month = resolve_period(period, year, month)
    if year == "ytd":
        latest_date = latest_financial_date(session)
        year = str(latest_date.year) if latest_date is not None else "all"
        month = "all"

    comparison_month = month if year == "all" and month != "all" else None
    month_cutoff = (
        date(int(year), int(month), 1)
        if year != "all" and month != "all"
        else None
    )
    history_year = "all" if comparison_month else year
    history_month = "all" if comparison_month or month_cutoff else month

    monthly_totals: dict[date, dict[str, int]] = {}
    for transaction in session.scalars(
        _income_statement(period, include_estimated, history_year, history_month)
    ):
        month = transaction.date.replace(day=1)
        totals = monthly_totals.setdefault(
            month,
            {"income": 0, "expense": 0, "tax": 0, "investment_gain_loss": 0},
        )
        totals["income"] += transaction.amount_cents

    for expense, _category in session.execute(_expense_statement(period, history_year, history_month)):
        month = expense.expense_date.replace(day=1)
        totals = monthly_totals.setdefault(
            month,
            {"income": 0, "expense": 0, "tax": 0, "investment_gain_loss": 0},
        )
        totals["expense"] += expense.amount_cents

    for transaction in session.scalars(
        _tax_statement(period, include_estimated, history_year, history_month)
    ):
        month = transaction.date.replace(day=1)
        totals = monthly_totals.setdefault(
            month,
            {"income": 0, "expense": 0, "tax": 0, "investment_gain_loss": 0},
        )
        totals["tax"] += transaction.amount_cents

    for transaction in session.scalars(_investment_statement(period, history_year, history_month)):
        month = transaction.transaction_date.replace(day=1)
        totals = monthly_totals.setdefault(
            month,
            {"income": 0, "expense": 0, "tax": 0, "investment_gain_loss": 0},
        )
        action = transaction.action.strip().casefold()
        if action in {"cash_income_dividend", "drip_dividend"}:
            totals["investment_gain_loss"] += transaction.amount_cents
        elif action == "fee_tax":
            totals["investment_gain_loss"] -= abs(transaction.amount_cents)
    if portfolio_history is not None:
        investment_gain_loss_by_month = get_investment_gain_loss_by_month(
            session,
            portfolio_history,
            unpriced_symbols,
        )
        for month, amount_cents in investment_gain_loss_by_month.items():
            totals = monthly_totals.setdefault(
                month,
                {"income": 0, "expense": 0, "tax": 0, "investment_gain_loss": 0},
            )
            totals["investment_gain_loss"] = amount_cents

    cumulative_wealth_cents = 0
    history: list[WealthHistoryPoint] = []
    for month, totals in sorted(monthly_totals.items()):
        if month_cutoff is not None and month > month_cutoff:
            break
        cumulative_wealth_cents += (
            totals["income"]
            - totals["expense"]
            - totals["tax"]
            + totals["investment_gain_loss"]
        )
        if comparison_month and month.month != int(comparison_month):
            continue
        history.append(
            WealthHistoryPoint(
                month=month.strftime("%Y-%m"),
                label=month.strftime("%b"),
                wealthCents=cumulative_wealth_cents,
            )
        )

    return history
