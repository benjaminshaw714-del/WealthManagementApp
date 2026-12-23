import asyncio
import csv
from datetime import date
import hashlib
from io import BytesIO, StringIO
import unittest
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, migrate_estimated_columns, migrate_monthly_records_table
from app.month_spreading import spread_monthly_amount
from app.models import (
    Expense,
    ExpenseCategory,
    ExpenseCsvImport,
    InvestmentCsvImport,
    InvestmentTransaction,
    IncomeTransaction,
    MonthlyRecord,
)
from app.main import import_expenses, import_investments, wealth_summary
from app.expense_import import (
    CsvAlreadyImportedError,
    CsvImportValidationError,
    import_expenses_csv,
)
from app.investment_import import (
    InvestmentCsvAlreadyImportedError,
    InvestmentCsvValidationError,
    import_investments_csv,
)
from app.investment_csv_cleaner import (
    FIDELITY_FUND_TICKER_MAP,
    InvestmentCsvCleaningError,
    clean_investment_csv,
)
from app.investment_service import (
    create_investment_transaction,
    get_investment_options,
    list_investment_transactions,
)
from app.portfolio_service import (
    PriceBar,
    _allocation_categories,
    get_investment_portfolio,
    normalize_yahoo_ticker,
)
from app.expense_service import (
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
from app.schemas import ExpenseCreate, ExpenseUpdate
from app.schemas import ExpenseCategoryUpdate, ExpenseSubcategoryUpdate
from app.schemas import (
    InvestmentPortfolioHistoryPoint,
    InvestmentPortfolioRead,
    InvestmentTransactionCreate,
)
from app.schemas import IncomeCreate, IncomeUpdate, TaxCreate, TaxUpdate
from app.service import get_period_options, get_wealth_history, get_wealth_summary
from app.income_service import create_income, list_income_categories, list_incomes, update_income
from app.income_service import forecast_income
from app.tax_service import (
    STARTER_TAX_CATEGORIES,
    create_tax,
    forecast_taxes,
    list_tax_categories,
    update_tax,
)


class WealthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        seed_expense_categories(self.session)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_all_time_summary_has_no_demo_data(self) -> None:
        summary = get_wealth_summary(self.session)

        self.assertEqual(summary.incomeCents, 0)
        self.assertEqual(summary.expenseCents, 0)
        self.assertEqual(summary.investmentCents, 0)
        self.assertEqual(summary.investmentGainLossCents, 0)
        self.assertEqual(summary.retainedCents, 0)
        self.assertEqual(summary.fundingGapCents, 0)
        self.assertEqual(summary.wealthCents, 0)
        self.assertIsNone(summary.savingsRatePercent)
        self.assertIsNone(summary.effectiveTaxRatePercent)
        self.assertIsNone(summary.previousPeriodComparison)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(MonthlyRecord)), 0)

    def test_summary_rates_use_income_expenses_and_taxes_and_null_for_zero_income(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-03-10", category="Salary", amountCents=10000),
        )
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        create_expense(
            self.session,
            ExpenseCreate(
                date="2026-03-12",
                subcategoryId=subcategory.id,
                description="Utilities",
                amountCents=3000,
            ),
        )
        create_tax(
            self.session,
            TaxCreate(date="2026-03-15", category="Federal", amountCents=2000),
        )
        for amount_cents in (2500, -1000):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date="2026-03-18",
                    account="Brokerage",
                    action="transfer",
                    amountCents=amount_cents,
                ),
            )

        summary = get_wealth_summary(self.session, "2026-03")
        self.assertEqual(summary.savingsRatePercent, 25)
        self.assertEqual(summary.effectiveTaxRatePercent, 20)

        self.session.query(IncomeTransaction).delete()
        zero_income_summary = get_wealth_summary(self.session, "2026-03")
        self.assertIsNone(zero_income_summary.savingsRatePercent)
        self.assertIsNone(zero_income_summary.effectiveTaxRatePercent)

    def test_year_over_year_summary_comparison_for_full_year(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        for year, income_cents, expense_cents, tax_cents, contributions_cents in (
            (2025, 10000, 3000, 2000, 2000),
            (2026, 20000, 6000, 1000, 6000),
        ):
            create_income(
                self.session,
                IncomeCreate(
                    date=f"{year}-03-10",
                    category="Salary",
                    amountCents=income_cents,
                ),
            )
            create_expense(
                self.session,
                ExpenseCreate(
                    date=f"{year}-03-12",
                    subcategoryId=subcategory.id,
                    description="Utilities",
                    amountCents=expense_cents,
                ),
            )
            create_tax(
                self.session,
                TaxCreate(
                    date=f"{year}-03-15",
                    category="Federal",
                    amountCents=tax_cents,
                ),
            )
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=f"{year}-03-18",
                    account="Brokerage",
                    action="transfer",
                    amountCents=contributions_cents,
                ),
            )

        summary = wealth_summary(year="2026", month="all", session=self.session)
        comparison = summary.previousPeriodComparison

        self.assertIsNotNone(comparison)
        self.assertEqual(comparison.comparisonLabel, "vs 2025")
        self.assertEqual(comparison.incomeDeltaPercent, 100)
        self.assertEqual(comparison.expenseDeltaPercent, 100)
        self.assertEqual(comparison.taxDeltaPercent, -50)
        self.assertEqual(comparison.wealthDeltaPercent, 160)
        self.assertEqual(comparison.savingsRateDeltaPoints, 10)
        self.assertEqual(comparison.effectiveTaxRateDeltaPoints, -15)

    def test_year_over_year_summary_comparison_for_matching_month(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        for year, month, income_cents, expense_cents, tax_cents in (
            (2025, "06", 1000, 100, 100),
            (2026, "06", 2000, 500, 200),
            (2026, "05", 9000, 1000, 500),
        ):
            create_income(
                self.session,
                IncomeCreate(
                    date=f"{year}-{month}-10",
                    category="Salary",
                    amountCents=income_cents,
                ),
            )
            create_expense(
                self.session,
                ExpenseCreate(
                    date=f"{year}-{month}-12",
                    subcategoryId=subcategory.id,
                    description="Utilities",
                    amountCents=expense_cents,
                ),
            )
            create_tax(
                self.session,
                TaxCreate(
                    date=f"{year}-{month}-15",
                    category="Federal",
                    amountCents=tax_cents,
                ),
            )

        summary = wealth_summary(year="2026", month="06", session=self.session)
        comparison = summary.previousPeriodComparison

        self.assertIsNotNone(comparison)
        self.assertEqual(summary.incomeCents, 2000)
        self.assertEqual(comparison.comparisonLabel, "vs Jun 2025")
        self.assertEqual(comparison.incomeDeltaPercent, 100)
        self.assertEqual(comparison.expenseDeltaPercent, 400)
        self.assertEqual(comparison.taxDeltaPercent, 100)
        self.assertEqual(comparison.wealthDeltaPercent, 62.5)

    def test_all_years_and_zero_baselines_have_null_comparison_deltas(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        create_income(
            self.session,
            IncomeCreate(
                date="2026-03-10",
                category="Salary",
                amountCents=7000,
            ),
        )
        create_expense(
            self.session,
            ExpenseCreate(
                date="2026-03-12",
                subcategoryId=subcategory.id,
                description="Utilities",
                amountCents=1000,
            ),
        )
        create_tax(
            self.session,
            TaxCreate(date="2026-03-15", category="Federal", amountCents=500),
        )

        all_years = wealth_summary(year="all", month="all", session=self.session)
        self.assertIsNone(all_years.previousPeriodComparison)

        current_year = wealth_summary(year="2026", month="all", session=self.session)
        comparison = current_year.previousPeriodComparison
        self.assertIsNotNone(comparison)
        self.assertIsNone(comparison.incomeDeltaPercent)
        self.assertIsNone(comparison.expenseDeltaPercent)
        self.assertIsNone(comparison.taxDeltaPercent)
        self.assertIsNone(comparison.wealthDeltaPercent)
        self.assertIsNone(comparison.savingsRateDeltaPoints)
        self.assertIsNone(comparison.effectiveTaxRateDeltaPoints)

    def test_year_over_year_comparison_respects_include_estimated(self) -> None:
        create_income(
            self.session,
            IncomeCreate(
                date="2025-03-10",
                category="Salary",
                amountCents=5000,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2025-03-11",
                category="Bonus",
                amountCents=5000,
                is_estimated=True,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2026-03-10",
                category="Salary",
                amountCents=10000,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2026-03-11",
                category="Bonus",
                amountCents=1000,
                is_estimated=True,
            ),
        )

        with_estimates = wealth_summary(
            year="2026",
            month="all",
            include_estimated=True,
            session=self.session,
        )
        without_estimates = wealth_summary(
            year="2026",
            month="all",
            include_estimated=False,
            session=self.session,
        )

        self.assertEqual(with_estimates.incomeCents, 11000)
        self.assertEqual(
            with_estimates.previousPeriodComparison.incomeDeltaPercent,
            10,
        )
        self.assertEqual(without_estimates.incomeCents, 10000)
        self.assertEqual(
            without_estimates.previousPeriodComparison.incomeDeltaPercent,
            100,
        )

    def test_legacy_monthly_records_are_excluded_from_visualization_summary(self) -> None:
        self.session.add(
            MonthlyRecord(
                month=date(2026, 2, 1),
                record_type="income",
                category="Demo salary",
                amount_cents=552000,
            )
        )
        self.session.commit()

        summary = get_wealth_summary(self.session, "2026-02")

        self.assertEqual(summary.incomeCents, 0)
        self.assertEqual(summary.expenseCents, 0)
        self.assertEqual(summary.investmentGainLossCents, 0)
        self.assertEqual(summary.wealthCents, 0)
        self.assertNotIn("2026-02", [option.id for option in get_period_options(self.session)])
        self.assertEqual(get_wealth_history(self.session), [])

    def test_month_history_returns_cumulative_points_through_selected_month(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-01-15", category="Salary", amountCents=480000),
        )
        create_income(
            self.session,
            IncomeCreate(date="2026-02-15", category="Salary", amountCents=520000),
        )
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        create_expense(
            self.session,
            ExpenseCreate(
                date="2026-01-20",
                subcategoryId=subcategory.id,
                description="Power bill",
                amountCents=100000,
            ),
        )
        create_expense(
            self.session,
            ExpenseCreate(
                date="2026-02-20",
                subcategoryId=subcategory.id,
                description="Power bill",
                amountCents=200000,
            ),
        )

        history = get_wealth_history(self.session, "2026-03")

        self.assertEqual([point.month for point in history], ["2026-01", "2026-02"])
        self.assertEqual([point.wealthCents for point in history], [380000, 700000])

    def test_year_month_filters_support_all_year_month_combinations(self) -> None:
        for transaction_date, amount_cents in (
            ("2024-06-15", 1000),
            ("2025-06-15", 2000),
            ("2025-07-15", 5000),
            ("2026-05-15", 4000),
            ("2026-06-15", 3000),
        ):
            create_income(
                self.session,
                IncomeCreate(
                    date=transaction_date,
                    category="Salary",
                    amountCents=amount_cents,
                ),
            )

        every_june = get_wealth_summary(self.session, year="all", month="06")
        year_2026 = get_wealth_summary(self.session, year="2026", month="all")
        june_2026 = get_wealth_summary(self.session, year="2026", month="06")
        june_history = get_wealth_history(self.session, year="all", month="06")
        year_month_history = get_wealth_history(
            self.session,
            year="2026",
            month="06",
        )

        self.assertEqual(every_june.incomeCents, 6000)
        self.assertEqual(year_2026.incomeCents, 7000)
        self.assertEqual(june_2026.incomeCents, 3000)
        self.assertEqual(
            [point.month for point in june_history],
            ["2024-06", "2025-06", "2026-06"],
        )
        self.assertEqual(
            [point.wealthCents for point in june_history],
            [1000, 3000, 15000],
        )
        self.assertEqual(
            [point.month for point in year_month_history],
            ["2026-05", "2026-06"],
        )
        self.assertEqual(
            [point.wealthCents for point in year_month_history],
            [4000, 7000],
        )

    def test_calendar_period_filters_cover_expenses_taxes_and_investments(self) -> None:
        food = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Food")
        )
        subcategory = create_expense_subcategory(self.session, food.id, "Snacks")
        for transaction_date, amount_cents in (
            ("2024-06-15", 200),
            ("2025-06-15", 400),
            ("2026-05-15", 800),
            ("2026-06-15", 600),
        ):
            create_expense(
                self.session,
                ExpenseCreate(
                    date=transaction_date,
                    subcategoryId=subcategory.id,
                    description="Groceries",
                    amountCents=amount_cents,
                ),
            )
            create_tax(
                self.session,
                TaxCreate(
                    date=transaction_date,
                    category="Federal",
                    amountCents=amount_cents,
                ),
            )
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Retirement",
                    action="transfer",
                    amountCents=amount_cents,
                ),
            )

        every_june = get_wealth_summary(self.session, year="all", month="06")
        year_2026 = get_wealth_summary(self.session, year="2026", month="all")
        june_2026 = get_wealth_summary(self.session, year="2026", month="06")

        self.assertEqual(every_june.expenseCents, 1200)
        self.assertEqual(every_june.taxCents, 1200)
        self.assertEqual(every_june.investmentCents, 1200)
        self.assertEqual(every_june.investmentContributionsCents, 1200)
        self.assertEqual(year_2026.expenseCents, 1400)
        self.assertEqual(year_2026.taxCents, 1400)
        self.assertEqual(year_2026.investmentCents, 1400)
        self.assertEqual(year_2026.investmentContributionsCents, 1400)
        self.assertEqual(june_2026.expenseCents, 600)
        self.assertEqual(june_2026.taxCents, 600)
        self.assertEqual(june_2026.investmentCents, 600)
        self.assertEqual(june_2026.investmentContributionsCents, 600)

    def test_period_options_and_ytd_follow_latest_expense_date(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Other")
        create_expense(
            self.session,
            ExpenseCreate(
                date="2026-11-08",
                subcategoryId=subcategory.id,
                description="Recent expense",
                amountCents=2345,
            ),
        )

        options = get_period_options(self.session)
        option_ids = [option.id for option in options]
        ytd_summary = get_wealth_summary(self.session, "ytd")
        ytd_history = get_wealth_history(self.session, "ytd")

        self.assertIn("ytd", option_ids)
        self.assertIn("2026", option_ids)
        self.assertIn("2026-11", option_ids)
        self.assertEqual(options[1].label, "Year to date (2026)")
        self.assertEqual(ytd_summary.expenseCents, 2345)
        self.assertEqual(ytd_history[-1].month, "2026-11")

    def test_investment_only_month_is_available_to_the_wealth_overview(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-09-10",
                account="Retirement",
                action="Buy",
                amountCents=-75000,
            ),
        )

        options = get_period_options(self.session)
        summary = get_wealth_summary(self.session, "2025-09")
        history = get_wealth_history(self.session, "2025-09")

        self.assertIn("2025", [option.id for option in options])
        self.assertIn("2025-09", [option.id for option in options])
        self.assertEqual(summary.investments, [])
        self.assertEqual(summary.investmentCents, 0)
        self.assertEqual(summary.investmentContributionsCents, 0)
        self.assertEqual(summary.fundingGapCents, 0)
        self.assertEqual(history[0].month, "2025-09")
        self.assertEqual(history[0].wealthCents, 0)

    def test_only_transfers_count_as_investment_contributions_or_withdrawals(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-03-10", category="Salary", amountCents=2000),
        )
        for action, amount_cents in (
            ("transfer", 1000),
            ("transfer", -300),
            ("cash_income_dividend", 200),
            ("drip_dividend", 50),
            ("buy", -900),
            ("sell", 700),
            ("fee_tax", -100),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date="2026-03-15",
                    account="Brokerage",
                    action=action,
                    amountCents=amount_cents,
                ),
            )

        summary = get_wealth_summary(self.session, "2026-03")

        self.assertEqual(summary.investmentContributionsCents, 1000)
        self.assertEqual(summary.investmentWithdrawalsCents, 300)
        self.assertEqual(summary.investments[0].amountCents, 1000)
        self.assertEqual(summary.retainedCents, 1300)
        self.assertEqual(summary.investmentGainLossCents, 150)
        self.assertEqual(summary.wealthCents, 2150)

    def test_transfer_flows_change_cash_retained_but_not_total_wealth(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-03-10", category="Salary", amountCents=10000),
        )
        no_transfers = get_wealth_summary(self.session, "2026-03")
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-03-15",
                account="Brokerage",
                action="transfer",
                amountCents=3000,
            ),
        )
        with_contribution = get_wealth_summary(self.session, "2026-03")
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-03-20",
                account="Brokerage",
                action="transfer",
                amountCents=-1000,
            ),
        )
        with_withdrawal = get_wealth_summary(self.session, "2026-03")

        self.assertEqual(no_transfers.retainedCents, 10000)
        self.assertEqual(with_contribution.retainedCents, 7000)
        self.assertEqual(with_withdrawal.retainedCents, 8000)
        self.assertEqual(no_transfers.wealthCents, with_contribution.wealthCents)
        self.assertEqual(with_contribution.wealthCents, with_withdrawal.wealthCents)

    def test_summary_uses_portfolio_valuation_when_available(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-03-10", category="Salary", amountCents=10000),
        )
        portfolio = InvestmentPortfolioRead(
            asOfDate=date(2026, 3, 31),
            currentValueCents=12500,
            totalGainLossCents=750,
            totalCostBasisCents=11750,
            totalUnrealizedGainLossCents=750,
            totalReturnPercent=6.38,
            annualizedReturnPercent=None,
            timeWeightedReturnPercent=None,
            annualizedTimeWeightedReturnPercent=None,
            benchmarkReturnPercent=None,
            history=[],
            holdings=[],
            marketCapAllocation=[],
            geographyAllocation=[],
            unpricedSymbols=[],
        )

        summary = get_wealth_summary(
            self.session,
            "2026-03",
            portfolio=portfolio,
        )

        self.assertEqual(summary.portfolioValueCents, 12500)
        self.assertEqual(summary.investmentGainLossCents, 750)
        self.assertEqual(summary.wealthCents, 10750)

    def test_summary_falls_back_when_market_price_lookup_fails(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-03-15",
                account="Brokerage",
                action="buy",
                symbol="ABC",
                quantity="1",
                price="100",
                amountCents=-10000,
            ),
        )

        with patch(
            "app.main.get_investment_portfolio",
            side_effect=RuntimeError("Yahoo Finance unavailable"),
        ):
            summary = wealth_summary(
                "2026-03",
                include_estimated=True,
                session=self.session,
            )

        self.assertEqual(summary.portfolioValueCents, 0)
        self.assertIsNotNone(summary.investmentDataWarning)
        self.assertIn("valuation is unavailable", summary.investmentDataWarning)

    def test_wealth_history_includes_monthly_market_gain_and_dividends_less_fees(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-01-10", category="Salary", amountCents=10000),
        )
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-01-15",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                amountCents=-5000,
            ),
        )
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-01-20",
                account="Brokerage",
                action="cash_income_dividend",
                amountCents=200,
            ),
        )
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2026-01-21",
                account="Brokerage",
                action="fee_tax",
                amountCents=50,
            ),
        )
        portfolio_history = [
            InvestmentPortfolioHistoryPoint(date=date(2026, 1, 31), valueCents=5500),
            InvestmentPortfolioHistoryPoint(date=date(2026, 2, 28), valueCents=6000),
        ]

        history = get_wealth_history(
            self.session,
            portfolio_history=portfolio_history,
        )

        self.assertEqual([point.wealthCents for point in history], [10650, 11150])

    def test_expense_transactions_are_summarized_and_added_to_history(self) -> None:
        category = create_expense_category(self.session, "Pets")
        subcategory = create_expense_subcategory(self.session, category.id, "Food")
        saved = create_expense(
            self.session,
            ExpenseCreate(
                date="2026-03-15",
                subcategoryId=subcategory.id,
                description="Dog food",
                amountCents=4250,
            ),
        )

        self.assertEqual(saved.broadCategory, "Pets")
        self.assertEqual(saved.subcategory, "Food")
        self.assertEqual(saved.amountCents, 4250)

        summary = get_wealth_summary(self.session, "2026-03")
        self.assertEqual(summary.expenseCents, 4250)
        self.assertEqual(summary.expenses[0].category, "Pets")
        history = get_wealth_history(self.session, "2026-03")
        self.assertEqual(history[-1].wealthCents, -saved.amountCents)

    def test_expense_spread_preserves_total_and_subcategory_links(self) -> None:
        category = create_expense_category(self.session, "Education")
        subcategory = create_expense_subcategory(self.session, category.id, "Tuition")

        saved = create_expense(
            self.session,
            ExpenseCreate(
                start_month="2026-01",
                end_month="2026-03",
                broad_category_id=category.id,
                subcategory_id=subcategory.id,
                description="Quarterly tuition",
                amount_cents=10001,
            ),
        )

        self.assertIsInstance(saved, list)
        self.assertEqual([row.date for row in saved], [
            date(2026, 1, 1),
            date(2026, 2, 1),
            date(2026, 3, 1),
        ])
        self.assertEqual([row.amountCents for row in saved], [3333, 3333, 3335])
        self.assertEqual(sum(row.amountCents for row in saved), 10001)
        self.assertEqual({row.broadCategory for row in saved}, {"Education"})
        self.assertEqual({row.subcategory for row in saved}, {"Tuition"})
        self.assertEqual({row.description for row in saved}, {"Quarterly tuition"})

    def test_income_single_entry_and_spread_preserve_exact_cents(self) -> None:
        single, single_replaced = create_income(
            self.session,
            IncomeCreate(
                date="2026-03-15",
                category="Salary",
                description="March payroll",
                amount_cents=12345,
            ),
        )
        spread, spread_replaced = create_income(
            self.session,
            IncomeCreate(
                start_month="2026-04",
                end_month="2026-06",
                category="Contract",
                description=None,
                amountCents=10001,
            ),
        )

        self.assertEqual(len(single), 1)
        self.assertEqual(single_replaced, 0)
        self.assertEqual(spread_replaced, 0)
        self.assertEqual(single[0].date, date(2026, 3, 15))
        self.assertEqual(single[0].amountCents, 12345)
        self.assertEqual([row.date for row in spread], [
            date(2026, 4, 1),
            date(2026, 5, 1),
            date(2026, 6, 1),
        ])
        self.assertEqual([row.amountCents for row in spread], [3333, 3333, 3335])
        self.assertEqual(sum(row.amountCents for row in spread), 10001)
        self.assertIn("Contract", list_income_categories(self.session))
        self.assertEqual(
            [row.date for row in list_incomes(self.session, date(2026, 4, 1), date(2026, 6, 30), 100)],
            [date(2026, 6, 1), date(2026, 5, 1), date(2026, 4, 1)],
        )
        self.assertEqual(
            self.session.scalar(select(func.count()).select_from(IncomeTransaction)),
            4,
        )

    def test_shared_month_spreading_returns_iso_dates_and_exact_remainder(self) -> None:
        self.assertEqual(
            spread_monthly_amount("2026-01", "2026-03", 10001),
            [
                ("2026-01-01", 3333),
                ("2026-02-01", 3333),
                ("2026-03-01", 3335),
            ],
        )
        with self.assertRaises(ValueError):
            spread_monthly_amount("2026-04", "2026-03", 100)

    def test_income_edit_persists_transaction_fields(self) -> None:
        saved = create_income(
            self.session,
            IncomeCreate(
                date="2026-07-14",
                category="Bonus",
                description="Quarterly bonus",
                amountCents=25000,
            ),
        )[0][0]
        edited = update_income(
            self.session,
            saved.id,
            IncomeUpdate(
                date="2026-08-03",
                category="Commission",
                description=None,
                amountCents=30000,
            ),
        )

        self.assertEqual(edited.date, date(2026, 8, 3))
        self.assertEqual(edited.category, "Commission")
        self.assertIsNone(edited.description)
        self.assertEqual(edited.amountCents, 30000)

    def test_actual_income_replaces_only_matching_estimates_in_its_month(self) -> None:
        create_income(
            self.session,
            IncomeCreate(
                start_month="2026-02",
                end_month="2026-03",
                category="Salary",
                amountCents=20000,
                is_estimated=True,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2026-02-10",
                category="Salary",
                amountCents=10000,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2026-02-12",
                category="Bonus",
                amountCents=2500,
                is_estimated=True,
            ),
        )

        records, replaced_count = create_income(
            self.session,
            IncomeCreate(
                date="2026-02-28",
                category="salary",
                amountCents=12000,
                replace_estimated=True,
            ),
        )

        self.assertEqual(replaced_count, 1)
        self.assertEqual(len(records), 1)
        saved = list_incomes(self.session, date(2026, 2, 1), date(2026, 3, 31), 100)
        self.assertEqual(
            [(row.category, row.date, row.amountCents, row.is_estimated) for row in saved],
            [
                ("Salary", date(2026, 3, 1), 10000, True),
                ("salary", date(2026, 2, 28), 12000, False),
                ("Bonus", date(2026, 2, 12), 2500, True),
                ("Salary", date(2026, 2, 10), 10000, False),
            ],
        )

    def test_income_forecast_prefers_actuals_adjusts_amounts_and_clamps_leap_day(self) -> None:
        create_income(
            self.session,
            IncomeCreate(
                date="2024-02-29",
                category="Salary",
                amountCents=10001,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2024-02-28",
                category="Salary",
                amountCents=40000,
                is_estimated=True,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2024-10-10",
                category="Consulting",
                amountCents=5000,
                is_estimated=True,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2025-01-15",
                category="Old forecast",
                amountCents=3000,
                is_estimated=True,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2025-01-16",
                category="Confirmed",
                amountCents=2000,
            ),
        )

        created_count, replaced_count = forecast_income(
            self.session, 2024, 2025, 10.0, True
        )
        self.assertEqual((created_count, replaced_count), (2, 1))
        target_rows = list_incomes(
            self.session, date(2025, 1, 1), date(2025, 12, 31), 100
        )
        estimates = [row for row in target_rows if row.is_estimated]
        self.assertEqual(
            [(row.date, row.category, row.amountCents) for row in estimates],
            [
                (date(2025, 10, 10), "Consulting", 5500),
                (date(2025, 2, 28), "Salary", 11001),
            ],
        )
        self.assertEqual(
            [(row.category, row.amountCents) for row in target_rows if not row.is_estimated],
            [("Confirmed", 2000)],
        )

        created_count, replaced_count = forecast_income(
            self.session, 2024, 2026, -10.0, True
        )
        self.assertEqual((created_count, replaced_count), (2, 0))
        negative_adjusted = list_incomes(
            self.session, date(2026, 1, 1), date(2026, 12, 31), 100
        )
        self.assertEqual(
            sorted(row.amountCents for row in negative_adjusted),
            [4500, 9001],
        )

    def test_tax_estimate_create_edit_and_forecast(self) -> None:
        spread, replaced_before_actual = create_tax(
            self.session,
            TaxCreate(
                start_month="2025-01",
                end_month="2025-02",
                category="Federal",
                amountCents=10001,
                is_estimated=True,
            ),
        )
        self.assertEqual(replaced_before_actual, 0)
        self.assertEqual([row.date for row in spread], [date(2025, 1, 1), date(2025, 2, 1)])
        self.assertEqual([row.amountCents for row in spread], [5000, 5001])
        self.assertEqual(sum(row.amountCents for row in spread), 10001)
        actuals, replaced_count = create_tax(
            self.session,
            TaxCreate(
                date="2025-01-15",
                category="federal",
                amountCents=5001,
                replace_estimated=True,
            ),
        )
        self.assertEqual(replaced_count, 1)
        self.assertEqual(actuals[0].date, date(2025, 1, 15))
        self.assertFalse(actuals[0].is_estimated)
        updated = update_tax(
            self.session,
            actuals[0].id,
            TaxUpdate(
                date="2025-01-16",
                category="Federal",
                amountCents=5001,
                is_estimated=True,
            ),
        )
        self.assertTrue(updated.is_estimated)
        self.assertTrue(
            set(STARTER_TAX_CATEGORIES).issubset(set(list_tax_categories(self.session)))
        )
        self.assertIn("Federal", list_tax_categories(self.session))
        create_tax(
            self.session,
            TaxCreate(date="2025-03-01", category="State", amountCents=3000),
        )
        created_count, replaced_count = forecast_taxes(
            self.session, 2025, 2026, 0.0, True
        )
        self.assertEqual((created_count, replaced_count), (3, 0))
        option_ids = [option.id for option in get_period_options(self.session)]
        self.assertIn("2025-02", option_ids)
        self.assertIn("2026-03", option_ids)

    def test_estimated_income_and_tax_filters_apply_to_summary_and_history(self) -> None:
        create_income(
            self.session,
            IncomeCreate(date="2026-04-15", category="Salary", amountCents=10000),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2026-04-20",
                category="Salary",
                amountCents=5000,
                is_estimated=True,
            ),
        )
        create_tax(
            self.session,
            TaxCreate(date="2026-04-16", category="Federal", amountCents=2000),
        )
        create_tax(
            self.session,
            TaxCreate(
                date="2026-04-21",
                category="Federal",
                amountCents=1000,
                is_estimated=True,
            ),
        )

        including = get_wealth_summary(self.session, "2026-04", include_estimated=True)
        excluding = get_wealth_summary(self.session, "2026-04", include_estimated=False)
        including_history = get_wealth_history(
            self.session, "2026-04", include_estimated=True
        )
        excluding_history = get_wealth_history(
            self.session, "2026-04", include_estimated=False
        )

        self.assertEqual(including.incomeCents, 15000)
        self.assertEqual(including.expenseCents, 0)
        self.assertEqual(including.taxCents, 3000)
        self.assertEqual(
            [(item.category, item.amountCents) for item in including.taxes],
            [("Federal", 3000)],
        )
        self.assertEqual(including.retainedCents, 12000)
        self.assertEqual(including.wealthCents, 12000)
        self.assertTrue(including.includesEstimatedData)
        self.assertEqual(excluding.incomeCents, 10000)
        self.assertEqual(excluding.expenseCents, 0)
        self.assertEqual(excluding.taxCents, 2000)
        self.assertEqual(excluding.retainedCents, 8000)
        self.assertEqual(excluding.wealthCents, 8000)
        self.assertFalse(excluding.includesEstimatedData)
        self.assertEqual(including_history[-1].wealthCents, 12000)
        self.assertEqual(excluding_history[-1].wealthCents, 8000)

    def test_income_transactions_are_used_instead_of_legacy_monthly_income(self) -> None:
        self.session.add(
            MonthlyRecord(
                month=date(2026, 3, 1),
                record_type="income",
                category="Demo salary",
                amount_cents=999999,
            )
        )
        self.session.commit()
        saved_amount = 700123
        create_income(
            self.session,
            IncomeCreate(
                date="2026-03-20",
                category="Consulting",
                description="March client work",
                amountCents=saved_amount,
            ),
        )
        create_income(
            self.session,
            IncomeCreate(
                date="2027-02-02",
                category="Interest",
                amountCents=2500,
            ),
        )

        summary = get_wealth_summary(self.session, "2026-03")
        history = get_wealth_history(self.session, "2026-03")
        options = get_period_options(self.session)
        month_options = [option.id for option in options]

        self.assertEqual(summary.incomeCents, saved_amount)
        self.assertEqual([(item.category, item.amountCents) for item in summary.income], [("Consulting", saved_amount)])
        self.assertEqual(history[-1].wealthCents, saved_amount)
        self.assertIn("2026-03", month_options)
        self.assertIn("2027", month_options)
        self.assertIn("2027-02", month_options)
        self.assertEqual(options[1].label, "Year to date (2027)")

    def test_retained_cash_uses_real_investment_outflows_and_reports_funding_gap(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Utilities")
        for month, income_cents, expense_cents, investment_cents in (
            ("2026-01", 10000, 1000, 3000),
            ("2026-02", 5000, 1000, 7000),
        ):
            create_income(
                self.session,
                IncomeCreate(
                    date=f"{month}-15",
                    category="Salary",
                    amountCents=income_cents,
                ),
            )
            create_expense(
                self.session,
                ExpenseCreate(
                    date=f"{month}-20",
                    subcategoryId=subcategory.id,
                    description="Utilities",
                    amountCents=expense_cents,
                ),
            )
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=f"{month}-25",
                    account="Brokerage",
                    action="Transfer",
                    amountCents=investment_cents,
                ),
            )

        covered = get_wealth_summary(self.session, "2026-01")
        shortfall = get_wealth_summary(self.session, "2026-02")

        self.assertEqual(covered.investmentCents, 3000)
        self.assertEqual(covered.investmentContributionsCents, 3000)
        self.assertEqual(covered.retainedCents, 6000)
        self.assertEqual(covered.fundingGapCents, 0)
        self.assertEqual(shortfall.investmentCents, 7000)
        self.assertEqual(shortfall.investmentContributionsCents, 7000)
        self.assertEqual(shortfall.retainedCents, -3000)
        self.assertEqual(shortfall.fundingGapCents, 3000)

    def test_expense_date_filters_are_inclusive(self) -> None:
        housing = next(
            category for category in self.session.query(ExpenseCategory)
            if category.name == "Housing"
        )
        subcategory = create_expense_subcategory(self.session, housing.id, "Other")
        for expense_date in ("2026-05-31", "2026-06-01", "2026-06-30", "2026-07-01"):
            create_expense(
                self.session,
                ExpenseCreate(
                    date=expense_date,
                    subcategoryId=subcategory.id,
                    description="Sample purchase",
                    amountCents=1000,
                ),
            )
        rows = list_expenses(self.session, date(2026, 6, 1), date(2026, 6, 30), 100)

        self.assertEqual([row.date for row in rows], [date(2026, 6, 30), date(2026, 6, 1)])

    def test_expense_and_category_edits_persist_and_update_transaction_labels(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        housing_read = next(
            item for item in list_expense_categories(self.session)
            if item.id == housing.id
        )
        rent = next(item for item in housing_read.subcategories if item.name == "Electricity")
        expense = create_expense(
            self.session,
            ExpenseCreate(
                date="2026-06-15",
                subcategoryId=rent.id,
                description="Power bill",
                amountCents=12000,
            ),
        )
        stored = self.session.scalar(select(Expense).where(Expense.id == expense.id))
        assert stored is not None
        edited = update_expense(
            self.session,
            stored.id,
            ExpenseUpdate(
                date="2026-06-16",
                subcategoryId=rent.id,
                description="Updated power bill",
                amountCents=13000,
            ),
        )
        renamed_subcategory = update_expense_subcategory(
            self.session,
            rent.id,
            ExpenseSubcategoryUpdate(name="Utilities"),
        )
        renamed_category = update_expense_category(
            self.session,
            housing.id,
            ExpenseCategoryUpdate(name="Home"),
        )
        refreshed = list_expenses(self.session, date(2026, 6, 1), date(2026, 6, 30), 100)[0]

        self.assertEqual(edited.description, "Updated power bill")
        self.assertEqual(edited.amountCents, 13000)
        self.assertEqual(renamed_subcategory.name, "Utilities")
        self.assertEqual(renamed_category.name, "Home")
        self.assertEqual(refreshed.broadCategory, "Home")
        self.assertEqual(refreshed.subcategory, "Utilities")

    def test_category_rename_rejects_duplicate_name_and_missing_ids(self) -> None:
        housing = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Housing")
        )
        food = self.session.scalar(
            select(ExpenseCategory).where(ExpenseCategory.name == "Food")
        )
        with self.assertRaises(ValueError):
            update_expense_category(
                self.session,
                housing.id,
                ExpenseCategoryUpdate(name=food.name),
            )
        with self.assertRaises(LookupError):
            update_expense(self.session, 9999, ExpenseUpdate(
                date="2026-06-16",
                subcategoryId=1,
                description="Missing",
                amountCents=100,
            ))

    def test_investment_csv_import_preserves_signed_flows_and_action_labels(self) -> None:
        content = (
            b"Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b"7/24/25,Brokerage,Buy,VT,Purchase shares,2.5,120.12345678,1.00,-301.31\n"
            b"7/25/25,Brokerage,Qualified Dividend,VT,Quarterly dividend,,,--,4.25\n"
            b"7/26/25,Retirement,Reinvest Shares,SPAXX,Money market reinvestment,0.12,1.00,,$0.12\n"
        )

        result = import_investments_csv(self.session, content, "transactions.csv")
        transactions = list_investment_transactions(
            self.session,
            date(2025, 1, 1),
            date(2025, 12, 31),
            "Brokerage",
            100,
        )
        options = get_investment_options(self.session)

        self.assertEqual(result.rowsImported, 3)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(InvestmentTransaction)), 3)
        self.assertEqual(transactions[0].action, "Qualified Dividend")
        self.assertEqual(transactions[0].amountCents, 425)
        self.assertEqual(transactions[1].amountCents, -30131)
        self.assertEqual(str(transactions[1].quantity), "2.50000000")
        self.assertEqual(str(transactions[1].price), "120.12345678")
        self.assertIn("2025", [option.id for option in options.periods])
        self.assertEqual(options.accounts, ["Brokerage", "Retirement"])

    def test_investment_csv_validation_is_atomic_and_exact_file_is_blocked(self) -> None:
        invalid = (
            b"Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b"7/24/25,Brokerage,Buy,VT,Valid row,1,100,,-100\n"
            b"bad-date,Brokerage,Buy,VT,Invalid row,1,100,,-100\n"
        )
        with self.assertRaises(InvestmentCsvValidationError) as error:
            import_investments_csv(self.session, invalid, "invalid.csv")
        self.assertIn("Row 3", error.exception.errors[0])
        self.assertEqual(self.session.scalar(select(func.count()).select_from(InvestmentTransaction)), 0)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(InvestmentCsvImport)), 0)

        valid = (
            b"Date,Account,Action,Description,Amount\n"
            b"2025-07-24,Brokerage,Buy,Purchase,-100.00\n"
        )
        import_investments_csv(self.session, valid, "valid.csv")
        with self.assertRaises(InvestmentCsvAlreadyImportedError):
            import_investments_csv(self.session, valid, "renamed.csv")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(InvestmentTransaction)), 1)

    def test_investment_import_accepts_schwab_and_fidelity_export_headers(self) -> None:
        schwab = (
            b"Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b'11/6/26,Taxable Brokerage,Buy,SCHX,Large cap ETF,1,$28.89 ,,"($1,234.56)"\n'
            b"11/5/26,Taxable Brokerage,Stock Split,ABC,Stock split,2,0.5,,\n"
        )
        fidelity = (
            b"Run Date,Account,Action,Symbol,Description,Type,Price ($),Quantity,Amount ($)\n"
            b"11/6/26,ROTH IRA,YOU BOUGHT FUND (VT) (Cash),VT,International ETF,Cash,152.55,2,-305.1\n"
        )

        schwab_rows = import_investments_csv(self.session, schwab, "schwab.csv")
        fidelity_rows = import_investments_csv(self.session, fidelity, "fidelity.csv")
        all_transactions = list_investment_transactions(
            self.session,
            date(2026, 1, 1),
            date(2026, 12, 31),
            None,
            100,
        )

        self.assertEqual(schwab_rows.rowsImported, 2)
        self.assertEqual(fidelity_rows.rowsImported, 1)
        self.assertEqual(len(all_transactions), 3)
        by_action = {transaction.action: transaction for transaction in all_transactions}
        self.assertEqual(by_action["Buy"].amountCents, -123456)
        self.assertEqual(by_action["Stock Split"].amountCents, 0)
        self.assertEqual(by_action["YOU BOUGHT FUND (VT) (Cash)"].amountCents, -30510)
        self.assertEqual(by_action["YOU BOUGHT FUND (VT) (Cash)"].symbol, "VT")

    def test_investment_import_accepts_cleaned_actions_and_blank_split_amounts(self) -> None:
        content = (
            b"Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b"2026-01-01,Brokerage,buy,ABC,Purchase,1,100,, -100\n"
            b"2026-01-02,Brokerage,sell,ABC,Sale,1,100,,100\n"
            b"2026-01-03,Brokerage,cash_income_dividend,ABC,Dividend,,,,1.25\n"
            b"2026-01-04,Brokerage,drip_dividend,ABC,Reinvested dividend,0,#DIV/0!,,1.25\n"
            b"2026-01-04,Brokerage,drip_buy,ABC,Reinvestment,0.0125,100,,-1.25\n"
            b"2026-01-05,Brokerage,transfer,,,,,,5.00\n"
            b"2026-01-06,Brokerage,fee_tax,ABC,Tax,,,, -0.50\n"
            b"2026-01-07,Brokerage,split,ABC,Stock split,2,50,,\n"
        )

        result = import_investments_csv(self.session, content, "cleaned-actions.csv")
        transactions = list_investment_transactions(
            self.session,
            date(2026, 1, 1),
            date(2026, 12, 31),
            "Brokerage",
            100,
        )
        by_action = {transaction.action: transaction for transaction in transactions}

        self.assertEqual(result.rowsImported, 8)
        self.assertEqual(set(by_action), {
            "buy",
            "sell",
            "cash_income_dividend",
            "drip_dividend",
            "drip_buy",
            "transfer",
            "fee_tax",
            "split",
        })
        self.assertEqual(by_action["transfer"].description, "")
        self.assertIsNone(by_action["drip_dividend"].price)
        self.assertEqual(by_action["split"].amountCents, 0)

    def test_raw_schwab_cleaner_injects_account_and_maps_actions(self) -> None:
        action_mappings = {
            "Buy": "buy",
            "Sell": "sell",
            "Reinvest Shares": "drip_buy",
            "Reinvest Dividend": "drip_dividend",
            "Qual Div Reinvest": "drip_dividend",
            "Qualified Dividend": "cash_income_dividend",
            "Cash Dividend": "cash_income_dividend",
            "Non-Qualified Div": "cash_income_dividend",
            "Bank Interest": "cash_income_dividend",
            "Cash In Lieu": "cash_income_dividend",
            "Pr Yr Cash Div": "cash_income_dividend",
            "Special Dividend": "cash_income_dividend",
            "MoneyLink Transfer": "transfer",
            "MoneyLink Return": "transfer",
            "Funds Received": "transfer",
            "Journal": "transfer",
            "Security Transfer": "transfer",
            "Foreign Tax Paid": "fee_tax",
            "ADR Mgmt Fee": "fee_tax",
            "Stock Split": "split",
        }
        source = StringIO(newline="")
        writer = csv.writer(source, lineterminator="\n")
        writer.writerow(["Date", "Action", "Symbol", "Description", "Quantity", "Price", "Fees & Comm", "Amount"])
        for action in action_mappings:
            writer.writerow(["2026-01-02", f" {action.upper()} ", "ABC", "Test row", "1", "10", "", "+1.25"])

        content = source.getvalue().encode()
        cleaned = clean_investment_csv(content)
        rows = list(csv.DictReader(StringIO(cleaned.decode("utf-8"))))

        self.assertEqual([row["Action"] for row in rows], list(action_mappings.values()))
        self.assertTrue(all(row["Account"] == "Taxable Brokerage" for row in rows))
        self.assertTrue(all(row["Amount"] == "+1.25" for row in rows))
        custom = clean_investment_csv(content, default_account=" Joint Taxable ")
        self.assertEqual(next(csv.DictReader(StringIO(custom.decode())))["Account"], "Joint Taxable")

    def test_raw_schwab_cleaner_reports_unknown_action_with_row_number(self) -> None:
        content = (
            b"Date,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b"2026-01-02,Unknown Event,ABC,Unknown,1,10,,1.00\n"
        )

        with self.assertRaises(InvestmentCsvCleaningError) as error:
            clean_investment_csv(content)

        self.assertIn("Row 2", error.exception.errors[0])
        self.assertIn("Unknown Event", error.exception.errors[0])

    def test_raw_fidelity_cleaner_normalizes_actions_fees_footers_and_fund_rows(self) -> None:
        source = StringIO(newline="")
        writer = csv.writer(source, lineterminator="\n")
        writer.writerow([
            "Run Date", "Account", "Account Number", "Action", "Symbol", "Description",
            "Settlement Date", "Quantity", "Price ($)", "Commission ($)", "Fees ($)",
            "Amount ($)", "Accrued Interest ($)", "Type",
        ])
        writer.writerows([
            ["2026-01-02", "Brokerage", "XXXX", "YOU BOUGHT AAPL", "AAPL", "Apple shares", "2026-01-04", "1", "20.00", "0.10", "0.05", "-20.00", "", "Cash"],
            ["2026-01-03", "Brokerage", "XXXX", "DIVIDEND RECEIVED", "AAPL", "Apple dividend", "2026-01-05", "", "", "", "", "1.25", "", "Cash"],
            ["2026-01-03", "Brokerage", "XXXX", "REINVESTMENT", "AAPL", "Apple reinvestment", "2026-01-05", "0.0125", "100.00", "", "", "-1.25", "", "Cash"],
            ["2026-01-04", "Brokerage", "XXXX", "DIVIDEND RECEIVED", "MSFT", "Microsoft dividend", "2026-01-06", "", "", "", "", "2.00", "", "Cash"],
            ["2026-01-05", "403(b)", "XXXX", "Contributions", "", "VG MS MIDCP IDX INST", "2026-01-07", "3", "", "", "", "100.00", "", "Cash"],
            ["2026-01-06", "401(a)", "XXXX", "Dividend", "", "FID CONTRAFUND", "2026-01-08", "2", "", "", "", "10.00", "", "Cash"],
            ["Date downloaded 2026-01-07", "", "", "Disclaimer", "", "Legal footer", "", "", "", "", "", "", "", ""],
            ["2026-01-07", "", "XXXX", "Other", "ABC", "Missing account footer", "", "", "", "", "", "1.00", "", ""],
        ])

        cleaned = clean_investment_csv(source.getvalue().encode())
        rows = list(csv.DictReader(StringIO(cleaned.decode("utf-8"))))

        self.assertEqual(
            [row["Action"] for row in rows],
            [
                "buy",
                "drip_dividend",
                "drip_buy",
                "cash_income_dividend",
                "transfer",
                "buy",
                "drip_dividend",
                "drip_buy",
            ],
        )
        self.assertEqual(rows[0]["Fees & Comm"], "0.15")
        self.assertEqual(FIDELITY_FUND_TICKER_MAP["VG MS MIDCP IDX INST"], "VMCIX")
        self.assertEqual(rows[4]["Amount"], "100.00")
        self.assertEqual(rows[5]["Symbol"], "VMCIX")
        self.assertEqual(rows[5]["Price"], "33.33")
        self.assertEqual(rows[5]["Amount"], "-100.00")
        self.assertEqual(rows[6]["Symbol"], "FCNTX")
        self.assertEqual(rows[6]["Amount"], "10.00")
        self.assertEqual(rows[7]["Price"], "5.00")
        self.assertEqual(rows[7]["Amount"], "-10.00")
        self.assertEqual(rows[1]["Account"], "Brokerage")

    def test_raw_fidelity_cleaner_reports_unknown_action_with_row_number(self) -> None:
        content = (
            b"Run Date,Account,Account Number,Action,Symbol,Description,Quantity,Price ($),Amount ($)\n"
            b"2026-01-02,Brokerage,XXXX,UNRECOGNIZED EVENT,ABC,Unknown,1,10,-10.00\n"
        )

        with self.assertRaises(InvestmentCsvCleaningError) as error:
            clean_investment_csv(content)

        self.assertIn("Row 2", error.exception.errors[0])
        self.assertIn("UNRECOGNIZED EVENT", error.exception.errors[0])

    def test_cleaned_investment_csv_passes_through_unchanged(self) -> None:
        content = (
            b"\xef\xbb\xbf Date , Account , Action , Symbol , Description , Quantity , Price , Fees & Comm , Amount \n"
            b"2026-01-02,Brokerage,buy,ABC,Purchase,1,10,, -10.00\n"
        )

        self.assertEqual(clean_investment_csv(content), content)

    def test_investment_import_endpoint_cleans_raw_schwab_and_fidelity_and_hashes_original(self) -> None:
        raw_schwab = (
            b"Date,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
            b"2026-01-02,Buy,ABC,Schwab purchase,1,10,,-10.00\n"
        )
        raw_fidelity = (
            b"Run Date,Account,Account Number,Action,Symbol,Description,Settlement Date,Quantity,Price ($),Commission ($),Fees ($),Amount ($),Accrued Interest ($)\n"
            b"2026-01-03,403(b),XXXX,Contributions,,VG MS SMCAP IDX INST,2026-01-05,2,,0,0,50.00,\n"
        )

        schwab_result = asyncio.run(
            import_investments(
                file=UploadFile(filename="schwab-raw.csv", file=BytesIO(raw_schwab)),
                default_account="Household Brokerage",
                session=self.session,
            )
        )
        with self.assertRaises(HTTPException) as duplicate_error:
            asyncio.run(
                import_investments(
                    file=UploadFile(filename="schwab-rerun.csv", file=BytesIO(raw_schwab)),
                    session=self.session,
                )
            )
        fidelity_result = asyncio.run(
            import_investments(
                file=UploadFile(filename="fidelity-raw.csv", file=BytesIO(raw_fidelity)),
                session=self.session,
            )
        )
        imported = list_investment_transactions(
            self.session,
            date(2026, 1, 1),
            date(2026, 12, 31),
            None,
            20,
        )
        schwab_import = self.session.scalar(
            select(InvestmentCsvImport).where(InvestmentCsvImport.filename == "schwab-raw.csv")
        )

        self.assertEqual(schwab_result.rowsImported, 1)
        self.assertEqual(duplicate_error.exception.status_code, 409)
        self.assertEqual(fidelity_result.rowsImported, 2)
        self.assertCountEqual(
            [(transaction.account, transaction.action, transaction.symbol) for transaction in imported],
            [
                ("403(b)", "buy", "VSCIX"),
                ("403(b)", "transfer", None),
                ("Household Brokerage", "buy", "ABC"),
            ],
        )
        self.assertEqual(schwab_import.sha256, hashlib.sha256(raw_schwab).hexdigest())

    def test_manual_investment_transaction_and_upload_handler(self) -> None:
        saved = self.session
        transaction = create_investment_transaction(
            saved,
            InvestmentTransactionCreate(
                date="2026-03-15",
                account="Brokerage",
                action="Buy",
                symbol="VT",
                description="Manual purchase",
                quantity="1.25",
                price="100.50",
                feesCents=25,
                amountCents=-12588,
            ),
        )
        self.assertEqual(transaction.amountCents, -12588)

        upload = UploadFile(
            filename="investment.csv",
            file=BytesIO(
                b"Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount\n"
                b"2025-07-24,Brokerage,Buy,VT,Imported purchase,1,100,,-100\n"
            ),
        )
        result = asyncio.run(import_investments(file=upload, session=self.session))
        self.assertEqual(result.rowsImported, 1)

    def test_investment_portfolio_values_holdings_and_period_return(self) -> None:
        for transaction_date, action, quantity, price, amount in (
            ("2025-01-02", "Buy", "10", "10", -10000),
            ("2025-02-02", "Sell", "-2", "15", 3000),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action=action,
                    symbol="AAA",
                    quantity=quantity,
                    price=price,
                    amountCents=amount,
                ),
            )

        def prices(symbols: set[str], start: date, end: date) -> dict[str, list[PriceBar]]:
            self.assertEqual(symbols, {"AAA"})
            return {
                "AAA": [
                    PriceBar(date(2025, 1, 2), 10),
                    PriceBar(date(2025, 1, 31), 12),
                    PriceBar(date(2025, 2, 28), 20),
                ],
            }

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 2, 28),
            "Brokerage",
            prices,
            benchmark_price_loader=lambda _symbols, start, end: {
                "^GSPC": [PriceBar(start, 100), PriceBar(end, 110)]
            },
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.currentValueCents, 16000)
        self.assertEqual(portfolio.totalGainLossCents, 9000)
        self.assertEqual([point.valueCents for point in portfolio.history], [12000, 16000])
        self.assertEqual(portfolio.holdings[0].quantity, 8)
        self.assertIsNotNone(portfolio.annualizedReturnPercent)

    def test_unpriced_trades_do_not_count_as_investment_gain_or_loss(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-02",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                quantity="10",
                price="10",
                amountCents=-10000,
            ),
        )

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 1, 31),
            "Brokerage",
            lambda _symbols, _start, _end: {"AAA": []},
            benchmark_price_loader=lambda _symbols, start, end: {
                "^GSPC": [PriceBar(start, 100), PriceBar(end, 110)]
            },
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.currentValueCents, 0)
        self.assertEqual(portfolio.totalGainLossCents, 0)
        self.assertIsNone(portfolio.timeWeightedReturnPercent)
        self.assertEqual(portfolio.unpricedSymbols, ["AAA"])

    def test_investment_portfolio_adjusts_historical_shares_for_stock_splits(self) -> None:
        for transaction_date, action, quantity, amount in (
            ("2025-01-02", "Buy", "2", -10000),
            ("2025-02-15", "Split", "2", 0),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action=action,
                    symbol="AAA",
                    quantity=quantity,
                    price="50" if action == "Buy" else None,
                    amountCents=amount,
                ),
            )

        def prices(symbols: set[str], start: date, end: date) -> dict[str, list[PriceBar]]:
            return {
                "AAA": [
                    PriceBar(date(2025, 1, 31), 25),
                    PriceBar(date(2025, 2, 15), 30, 2),
                    PriceBar(date(2025, 2, 28), 30),
                ],
            }

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 2, 28),
            "Brokerage",
            prices,
            benchmark_price_loader=lambda _symbols, start, end: {
                "^GSPC": [PriceBar(start, 100), PriceBar(end, 110)]
            },
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.currentValueCents, 12000)
        self.assertEqual(portfolio.holdings[0].quantity, 4)
        self.assertEqual([point.valueCents for point in portfolio.history], [10000, 12000])

    def test_investment_portfolio_compares_a_month_across_years(self) -> None:
        for transaction_date in (
            "2024-06-15",
            "2025-06-15",
            "2026-06-15",
            "2026-07-15",
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Retirement",
                    action="Buy" if transaction_date.endswith("06-15") else "Transfer",
                    symbol="AAA" if transaction_date.endswith("06-15") else None,
                    quantity="1" if transaction_date.endswith("06-15") else None,
                    price="10" if transaction_date.endswith("06-15") else None,
                    amountCents=-1000 if transaction_date.endswith("06-15") else 0,
                ),
            )

        def prices(symbols: set[str], start: date, end: date) -> dict[str, list[PriceBar]]:
            return {
                "AAA": [
                    PriceBar(date(2024, 6, 30), 10),
                    PriceBar(date(2025, 6, 30), 12),
                    PriceBar(date(2026, 6, 30), 14),
                ],
            }

        portfolio = get_investment_portfolio(
            self.session,
            None,
            None,
            None,
            prices,
            year="all",
            month="06",
            benchmark_price_loader=lambda _symbols, start, end: {
                "^GSPC": [PriceBar(start, 100), PriceBar(end, 110)]
            },
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.asOfDate, date(2026, 6, 30))
        self.assertEqual(
            [point.date for point in portfolio.history],
            [date(2024, 6, 30), date(2025, 6, 30), date(2026, 6, 30)],
        )

    def test_portfolio_allocation_includes_sorted_positions_and_portfolio_percentages(self) -> None:
        for symbol, quantity, amount in (
            ("AAA", "1", -1000),
            ("BBB", "2", -4000),
            ("CCC", "3", -9000),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date="2025-01-02",
                    account="Brokerage",
                    action="buy",
                    symbol=symbol,
                    quantity=quantity,
                    amountCents=amount,
                ),
            )

        def prices(symbols: set[str], _start: date, _end: date) -> dict[str, list[PriceBar]]:
            self.assertEqual(symbols, {"AAA", "BBB", "CCC"})
            return {
                "AAA": [PriceBar(date(2025, 1, 31), 10)],
                "BBB": [PriceBar(date(2025, 1, 31), 20)],
                "CCC": [PriceBar(date(2025, 1, 31), 30)],
            }

        def metadata(_symbols: set[str]) -> dict[str, dict[str, object]]:
            return {
                "AAA": {"marketCap": 20_000_000_000, "country": "United States"},
                "BBB": {"marketCap": 20_000_000_000, "country": "United States"},
                "CCC": {"marketCap": 5_000_000_000, "country": "United States"},
            }

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 1, 31),
            "Brokerage",
            prices,
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=metadata,
        )
        large_cap = next(
            allocation for allocation in portfolio.marketCapAllocation
            if allocation.category == "Large Cap"
        )

        self.assertEqual(
            [position.symbol for position in large_cap.positions],
            ["BBB", "AAA"],
        )
        self.assertEqual(
            [position.marketValueCents for position in large_cap.positions],
            [4000, 1000],
        )
        self.assertAlmostEqual(large_cap.positions[0].percentOfPortfolio, 4000 / 14000 * 100)
        self.assertAlmostEqual(large_cap.positions[1].percentOfPortfolio, 1000 / 14000 * 100)

    def test_benchmark_uses_total_return_index_and_prior_trading_close(self) -> None:
        benchmark_calls: list[tuple[set[str], date, date]] = []

        def benchmark(
            symbols: set[str],
            start: date,
            end: date,
        ) -> dict[str, list[PriceBar]]:
            benchmark_calls.append((symbols, start, end))
            return {
                "^SP500TR": [
                    PriceBar(date(2024, 12, 31), 100),
                    PriceBar(date(2025, 1, 2), 125),
                    PriceBar(date(2025, 1, 10), 110),
                ],
            }

        portfolio = get_investment_portfolio(
            self.session,
            date(2025, 1, 1),
            date(2025, 1, 10),
            None,
            benchmark_price_loader=benchmark,
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(len(benchmark_calls), 1)
        self.assertEqual(benchmark_calls[0][0], {"^SP500TR"})
        self.assertEqual(benchmark_calls[0][1], date(2024, 12, 18))
        self.assertAlmostEqual(portfolio.benchmarkReturnPercent or 0, 10)

    def test_benchmark_falls_back_to_price_index_when_total_return_index_is_unavailable(self) -> None:
        benchmark_symbols: list[set[str]] = []

        def benchmark(
            symbols: set[str],
            start: date,
            end: date,
        ) -> dict[str, list[PriceBar]]:
            benchmark_symbols.append(symbols)
            if symbols == {"^SP500TR"}:
                return {"^SP500TR": []}
            return {"^GSPC": [PriceBar(date(2024, 12, 31), 100), PriceBar(end, 105)]}

        portfolio = get_investment_portfolio(
            self.session,
            date(2025, 1, 1),
            date(2025, 1, 10),
            None,
            benchmark_price_loader=benchmark,
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(benchmark_symbols, [{"^SP500TR"}, {"^GSPC"}])
        self.assertAlmostEqual(portfolio.benchmarkReturnPercent or 0, 5)

    def test_time_weighted_return_is_independent_of_deposit_size_and_timing(self) -> None:
        for transaction_date, symbol, quantity, amount in (
            ("2025-01-01", "AAA", "10", -100000),
            ("2025-01-10", "BBB", "500", -10000000),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action="buy",
                    symbol=symbol,
                    quantity=quantity,
                    amountCents=amount,
                ),
            )

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 1, 20),
            "Brokerage",
            lambda _symbols, _start, _end: {
                "AAA": [
                    PriceBar(date(2025, 1, 1), 100),
                    PriceBar(date(2025, 1, 10), 200),
                    PriceBar(date(2025, 1, 20), 180),
                ],
                "BBB": [
                    PriceBar(date(2025, 1, 10), 200),
                    PriceBar(date(2025, 1, 20), 180),
                ],
            },
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=lambda _symbols: {},
        )

        self.assertAlmostEqual(portfolio.timeWeightedReturnPercent or 0, 80)
        self.assertLess(portfolio.annualizedReturnPercent or 0, 0)
        self.assertIsNone(portfolio.annualizedTimeWeightedReturnPercent)

    def test_time_weighted_return_starts_at_first_purchase_and_includes_cash_dividends_and_fees(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-10",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                quantity="10",
                amountCents=-100000,
            ),
        )
        for transaction_date, action, amount in (
            ("2025-01-15", "cash_income_dividend", 5000),
            ("2025-01-16", "fee_tax", -1000),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action=action,
                    amountCents=amount,
                ),
            )

        portfolio = get_investment_portfolio(
            self.session,
            date(2025, 1, 1),
            date(2025, 1, 20),
            "Brokerage",
            lambda _symbols, _start, _end: {
                "AAA": [
                    PriceBar(date(2025, 1, 10), 100),
                    PriceBar(date(2025, 1, 20), 120),
                ],
            },
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=lambda _symbols: {},
        )

        self.assertAlmostEqual(portfolio.timeWeightedReturnPercent or 0, 24)
        self.assertIsNone(portfolio.annualizedTimeWeightedReturnPercent)

    def test_drip_dividend_and_purchase_remain_invested_without_double_counting(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-10",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                quantity="10",
                amountCents=-100000,
            ),
        )
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-15",
                account="Brokerage",
                action="drip_dividend",
                symbol="AAA",
                amountCents=5000,
            ),
        )
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-15",
                account="Brokerage",
                action="drip_buy",
                symbol="AAA",
                quantity="0.52631579",
                amountCents=-5000,
            ),
        )

        portfolio = get_investment_portfolio(
            self.session,
            date(2025, 1, 1),
            date(2025, 1, 20),
            "Brokerage",
            lambda _symbols, _start, _end: {
                "AAA": [
                    PriceBar(date(2025, 1, 10), 100),
                    PriceBar(date(2025, 1, 15), 95),
                    PriceBar(date(2025, 1, 20), 114),
                ],
            },
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=lambda _symbols: {},
        )

        self.assertAlmostEqual(portfolio.timeWeightedReturnPercent or 0, 20)

    def test_annualized_time_weighted_return_requires_at_least_one_year(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2024-01-01",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                quantity="1",
                amountCents=-10000,
            ),
        )

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 1, 2),
            "Brokerage",
            lambda _symbols, _start, _end: {
                "AAA": [
                    PriceBar(date(2024, 1, 1), 100),
                    PriceBar(date(2025, 1, 2), 110),
                ],
            },
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=lambda _symbols: {},
        )

        self.assertAlmostEqual(portfolio.timeWeightedReturnPercent or 0, 10)
        self.assertIsNotNone(portfolio.annualizedTimeWeightedReturnPercent)
        expected = (1.1 ** (365.25 / 367) - 1) * 100
        self.assertAlmostEqual(portfolio.annualizedTimeWeightedReturnPercent or 0, expected)

    def test_dividends_increase_total_gain_without_reducing_net_invested_return_denominator(self) -> None:
        create_investment_transaction(
            self.session,
            InvestmentTransactionCreate(
                date="2025-01-02",
                account="Brokerage",
                action="buy",
                symbol="AAA",
                quantity="1",
                amountCents=-10000,
            ),
        )
        for transaction_date, action in (
            ("2025-01-15", "cash_income_dividend"),
            ("2025-01-20", "drip_dividend"),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action=action,
                    symbol="AAA",
                    amountCents=500,
                ),
            )

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 1, 31),
            "Brokerage",
            lambda _symbols, _start, _end: {
                "AAA": [PriceBar(date(2025, 1, 31), 110)],
            },
            benchmark_price_loader=lambda _symbols, _start, _end: {},
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.totalGainLossCents, 2000)
        self.assertAlmostEqual(portfolio.totalReturnPercent or 0, 20)

    def test_yahoo_ticker_normalization_preserves_brokerage_conventions(self) -> None:
        self.assertEqual(normalize_yahoo_ticker("BRKB"), "BRK-B")
        self.assertEqual(normalize_yahoo_ticker("BRK.B"), "BRK-B")
        self.assertEqual(normalize_yahoo_ticker("BF.B"), "BF-B")

    def test_portfolio_cost_basis_tracks_buys_drips_sales_and_transfers(self) -> None:
        for transaction_date, action, quantity, amount, price in (
            ("2025-01-02", "Buy", "10", -100000, "100"),
            ("2025-01-15", "drip_buy", "2", -20000, "100"),
            ("2025-02-02", "Sell", "-3", 45000, "150"),
            ("2025-02-15", "Security Transfer", "-1", 0, None),
            ("2025-02-20", "Transfer", "1", 0, "80"),
        ):
            create_investment_transaction(
                self.session,
                InvestmentTransactionCreate(
                    date=transaction_date,
                    account="Brokerage",
                    action=action,
                    symbol="BRKB",
                    quantity=quantity,
                    price=price,
                    amountCents=amount,
                ),
            )

        def prices(symbols: set[str], start: date, end: date) -> dict[str, list[PriceBar]]:
            self.assertEqual(symbols, {"BRK-B"})
            return {"BRK-B": [PriceBar(date(2025, 2, 28), 120)]}

        portfolio = get_investment_portfolio(
            self.session,
            None,
            date(2025, 2, 28),
            "Brokerage",
            prices,
            benchmark_price_loader=lambda _symbols, start, end: {
                "^GSPC": [PriceBar(start, 100), PriceBar(end, 110)]
            },
            metadata_loader=lambda _symbols: {},
        )

        self.assertEqual(portfolio.totalCostBasisCents, 88000)
        self.assertEqual(portfolio.totalUnrealizedGainLossCents, 20000)
        self.assertEqual(portfolio.holdings[0].costBasisCents, 88000)
        self.assertEqual(portfolio.holdings[0].quantity, 9)
        self.assertEqual(portfolio.holdings[0].symbol, "BRK-B")
        self.assertEqual(
            self.session.scalar(
                select(InvestmentTransaction.symbol)
                .where(InvestmentTransaction.symbol == "BRKB")
                .limit(1)
            ),
            "BRKB",
        )
        self.assertAlmostEqual(portfolio.benchmarkReturnPercent or 0, 10)

    def test_portfolio_allocation_uses_fund_fallbacks(self) -> None:
        self.assertEqual(
            _allocation_categories("VT", {}),
            ("Broad/Blended", "Global / Blended"),
        )
        self.assertEqual(
            _allocation_categories("VTI", {}),
            ("Broad/Blended", "Domestic / US"),
        )
        self.assertEqual(
            _allocation_categories("VXUS", {}),
            ("Broad/Blended", "International"),
        )

    def test_category_names_are_unique_without_case_sensitivity(self) -> None:
        with self.assertRaises(ValueError):
            create_expense_category(self.session, "housing")

        with self.assertRaises(LookupError):
            create_expense_subcategory(self.session, 9999, "Other")

    def test_csv_import_creates_missing_categories_and_expenses(self) -> None:
        content = (
            b"Date,Broad Category,Subcategory,Description,Amount\n"
            b"7/15/2025,Pet Care,Food,\"Food, treats\",$12.34\n"
            b"2025-08-01,Pet Care,Vet,Annual visit,125.00\n"
        )

        result = import_expenses_csv(self.session, content, "expenses.csv")

        self.assertEqual(result.rowsImported, 2)
        self.assertEqual(result.categoriesCreated, 1)
        self.assertEqual(result.subcategoriesCreated, 2)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Expense)), 2)
        self.assertEqual(self.session.scalar(select(func.sum(Expense.amount_cents))), 13734)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(ExpenseCsvImport)), 1)

    def test_csv_import_validation_is_all_or_nothing(self) -> None:
        content = (
            b"date,broad_category,subcategory,description,amount\n"
            b"2025-07-15,New Category,Food,Valid row,12.34\n"
            b"not-a-date,New Category,Food,Invalid row,5.00\n"
        )

        with self.assertRaises(CsvImportValidationError) as error:
            import_expenses_csv(self.session, content, "bad.csv")

        self.assertIn("Row 3", error.exception.errors[0])
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Expense)), 0)
        self.assertEqual(
            self.session.scalar(select(func.count()).select_from(ExpenseCategory)),
            7,
        )
        self.assertEqual(self.session.scalar(select(func.count()).select_from(ExpenseCsvImport)), 0)

    def test_csv_import_rejects_reimport_of_exact_file(self) -> None:
        content = (
            b"date,broad_category,subcategory,description,amount\n"
            b"2025-07-15,Housing,Rent,Monthly rent,1000.00\n"
        )
        import_expenses_csv(self.session, content, "expenses.csv")

        with self.assertRaises(CsvAlreadyImportedError):
            import_expenses_csv(self.session, content, "renamed.csv")

        self.assertEqual(self.session.scalar(select(func.count()).select_from(Expense)), 1)

    def test_csv_import_reports_missing_columns(self) -> None:
        with self.assertRaises(CsvImportValidationError) as error:
            import_expenses_csv(
                self.session,
                b"date,amount\n2025-07-15,12.00\n",
                "incomplete.csv",
            )

        self.assertIn("broad category", error.exception.errors[0])

    def test_expense_import_api_handler_accepts_uploaded_csv(self) -> None:
        upload = UploadFile(
            filename="expenses.csv",
            file=BytesIO(
                b"date,broad_category,subcategory,description,amount\n"
                b"2025-07-15,Housing,Rent,Monthly rent,1800.00\n"
            ),
        )

        result = asyncio.run(import_expenses(file=upload, session=self.session))

        self.assertEqual(result.rowsImported, 1)
        self.assertEqual(result.categoriesCreated, 0)
        self.assertEqual(result.subcategoriesCreated, 0)

    def test_legacy_monthly_table_is_renamed_without_losing_rows(self) -> None:
        migration_engine = create_engine("sqlite://")
        try:
            with migration_engine.begin() as connection:
                connection.exec_driver_sql(
                    "CREATE TABLE monthly_records "
                    "(id INTEGER PRIMARY KEY, month DATE, record_type VARCHAR(24), "
                    "category VARCHAR(100), amount_cents INTEGER)"
                )
                connection.exec_driver_sql(
                    "CREATE INDEX ix_monthly_records_month_type "
                    "ON monthly_records (month, record_type)"
                )
                connection.exec_driver_sql(
                    "INSERT INTO monthly_records "
                    "(month, record_type, category, amount_cents) "
                    "VALUES ('2026-01-01', 'income', 'Salary', 12345)"
                )

            migrate_monthly_records_table(migration_engine)

            with migration_engine.connect() as connection:
                tables = set(inspect(connection).get_table_names())
                indexes = {
                    index["name"]
                    for index in inspect(connection).get_indexes("test_monthly_records")
                }
                row = connection.exec_driver_sql(
                    "SELECT month, record_type, category, amount_cents "
                    "FROM test_monthly_records"
                ).one()

            self.assertNotIn("monthly_records", tables)
            self.assertIn("test_monthly_records", tables)
            self.assertIn("ix_test_monthly_records_month_type", indexes)
            self.assertEqual(row, ("2026-01-01", "income", "Salary", 12345))
        finally:
            migration_engine.dispose()

    def test_estimated_column_migration_preserves_existing_income_and_tax_rows(self) -> None:
        migration_engine = create_engine("sqlite://")
        try:
            with migration_engine.begin() as connection:
                for table_name in ("income_transactions", "tax_transactions"):
                    connection.exec_driver_sql(
                        f"CREATE TABLE {table_name} "
                        "(id INTEGER PRIMARY KEY, date DATE NOT NULL, "
                        "category VARCHAR(100) NOT NULL, description TEXT, "
                        "amount_cents INTEGER NOT NULL)"
                    )
                    connection.exec_driver_sql(
                        f"INSERT INTO {table_name} "
                        "(id, date, category, description, amount_cents) "
                        "VALUES (1, '2025-06-15', 'Existing', 'kept', 12345)"
                    )

            migrate_estimated_columns(migration_engine)

            with migration_engine.connect() as connection:
                for table_name in ("income_transactions", "tax_transactions"):
                    columns = {
                        column["name"]
                        for column in inspect(connection).get_columns(table_name)
                    }
                    saved_row = connection.exec_driver_sql(
                        f"SELECT date, category, description, amount_cents, is_estimated "
                        f"FROM {table_name} WHERE id = 1"
                    ).one()
                    self.assertIn("is_estimated", columns)
                    self.assertEqual(
                        saved_row,
                        ("2025-06-15", "Existing", "kept", 12345, 0),
                    )
        finally:
            migration_engine.dispose()


if __name__ == "__main__":
    unittest.main()
