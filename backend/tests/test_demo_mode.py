import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main as main_module
from app.database import Base, get_session
from app.demo_data import seed_demo_data
from app.main import app
from app.models import (
    Expense,
    ExpenseCategory,
    IncomeTransaction,
    InvestmentTransaction,
    TaxTransaction,
)
from app.schemas import InvestmentPortfolioRead


BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]


def asgi_get(path: str) -> tuple[int, dict]:
    messages = []
    request_sent = False

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    response_start = next(
        message for message in messages if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return response_start["status"], json.loads(response_body)


class DemoDatabaseSelectionTests(unittest.TestCase):
    def test_demo_mode_selects_isolated_database_without_connecting_to_real_database(self) -> None:
        check_database = """
import sqlite3
calls = []
original_connect = sqlite3.connect
def guarded_connect(database, *args, **kwargs):
    calls.append(str(database))
    if str(database).endswith("Databases.sqlite3"):
        raise AssertionError("real database connection attempted")
    return original_connect(database, *args, **kwargs)
sqlite3.connect = guarded_connect
from app import database
assert database.DEMO_MODE is True
assert database.DATABASE_PATH.name == "demo.sqlite3"
assert database.engine.url.database == str(database.DATABASE_PATH)
assert calls == []
"""
        for value in (" TrUe ", "1"):
            with self.subTest(value=value):
                environment = os.environ.copy()
                environment["DEMO_MODE"] = value
                subprocess.run(
                    [sys.executable, "-c", check_database],
                    cwd=BACKEND_DIRECTORY,
                    env=environment,
                    check=True,
                )

    def test_non_demo_mode_selects_regular_database_without_opening_it(self) -> None:
        check_database = """
import sqlite3
calls = []
original_connect = sqlite3.connect
def guarded_connect(database, *args, **kwargs):
    calls.append(str(database))
    raise AssertionError("database connection attempted during import")
sqlite3.connect = guarded_connect
from app import database
assert database.DEMO_MODE is False
assert database.DATABASE_PATH.name == "Databases.sqlite3"
assert calls == []
"""
        environment = os.environ.copy()
        environment.pop("DEMO_MODE", None)
        subprocess.run(
            [sys.executable, "-c", check_database],
            cwd=BACKEND_DIRECTORY,
            env=environment,
            check=True,
        )


class DemoDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_seeding_is_idempotent_and_creates_valid_transactions(self) -> None:
        first_insert_count = seed_demo_data(self.session, date(2026, 12, 13))
        counts = {
            model.__name__: self.session.scalar(
                select(func.count()).select_from(model)
            )
            for model in (
                Expense,
                IncomeTransaction,
                TaxTransaction,
                InvestmentTransaction,
            )
        }

        self.assertGreater(first_insert_count, 0)
        self.assertEqual(seed_demo_data(self.session, date(2026, 12, 13)), 0)
        self.assertEqual(
            counts,
            {
                model.__name__: self.session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in (
                    Expense,
                    IncomeTransaction,
                    TaxTransaction,
                    InvestmentTransaction,
                )
            },
        )
        self.assertEqual(
            {
                row[0]
                for row in self.session.execute(
                    select(IncomeTransaction.date).distinct()
                ).all()
            },
            {
                date(year, month, 5)
                for year in (2024, 2025, 2026)
                for month in range(1, 13)
            }
            | {
                date(2024, 12, 10),
                date(2025, 12, 10),
                date(2026, 12, 10),
                date(2024, 3, 8),
                date(2024, 6, 8),
                date(2024, 9, 8),
                date(2024, 12, 8),
                date(2025, 3, 8),
                date(2025, 6, 8),
                date(2025, 9, 8),
                date(2025, 12, 8),
                date(2026, 3, 8),
                date(2026, 6, 8),
                date(2026, 9, 8),
                date(2026, 12, 8),
            },
        )
        self.assertEqual(
            self.session.scalar(select(func.count()).select_from(ExpenseCategory)),
            7,
        )
        self.assertEqual(
            {
                name
                for (name,) in self.session.execute(
                    select(ExpenseCategory.name)
                ).all()
            },
            {
                "Housing",
                "Food",
                "Transportation",
                "Health",
                "Entertainment",
                "Travel",
                "Philanthropy",
            },
        )
        self.assertEqual(
            {
                row.category
                for row in self.session.scalars(select(TaxTransaction)).all()
            },
            {
                "Federal Income Tax",
                "State Income Tax",
                "Social Security (FICA)",
                "Medicare",
            },
        )
        self.assertTrue(
            all(
                row.is_estimated
                for row in self.session.scalars(
                    select(IncomeTransaction).where(
                        IncomeTransaction.date >= date(2026, 1, 1)
                    )
                ).all()
            )
        )
        self.assertFalse(
            any(
                row.is_estimated
                for row in self.session.scalars(
                    select(IncomeTransaction).where(
                        IncomeTransaction.date < date(2026, 1, 1)
                    )
                ).all()
            )
        )
        for model in (Expense, IncomeTransaction, TaxTransaction):
            self.assertEqual(
                self.session.scalar(
                    select(func.count()).select_from(model).where(
                        model.amount_cents <= 0
                    )
                ),
                0,
            )

        investment_rows = self.session.scalars(
            select(InvestmentTransaction)
        ).all()
        self.assertTrue(all(row.amount_cents != 0 for row in investment_rows))
        required_actions = {
            "transfer",
            "buy",
            "drip_dividend",
            "drip_buy",
            "cash_income_dividend",
        }
        required_symbols = {"VTI", "VXUS", "SCHD", "BND"}
        for account in ("Taxable Brokerage", "Roth IRA"):
            account_rows = [row for row in investment_rows if row.account == account]
            self.assertEqual({row.action for row in account_rows}, required_actions)
            self.assertEqual(
                {row.symbol for row in account_rows if row.symbol is not None},
                required_symbols,
            )
            for row in account_rows:
                if row.action == "transfer" or row.action in {
                    "drip_dividend",
                    "cash_income_dividend",
                }:
                    self.assertGreater(row.amount_cents, 0)
                else:
                    self.assertLess(row.amount_cents, 0)
                    self.assertGreater(row.quantity, 0)
                    self.assertGreater(row.price, 0)

    def test_demo_startup_seeds_only_when_transaction_tables_are_empty(self) -> None:
        async def run_lifespan():
            async with main_module.lifespan(app):
                pass

        for already_seeded in (False, True):
            with self.subTest(already_seeded=already_seeded):
                session_context = MagicMock()
                with (
                    patch.object(main_module, "DEMO_MODE", True),
                    patch.object(main_module, "migrate_monthly_records_table"),
                    patch.object(main_module, "migrate_estimated_columns"),
                    patch.object(main_module.Base.metadata, "create_all"),
                    patch.object(
                        main_module,
                        "SessionLocal",
                        return_value=session_context,
                    ),
                    patch.object(main_module, "seed_expense_categories"),
                    patch.object(
                        main_module,
                        "has_transactions",
                        return_value=already_seeded,
                    ),
                    patch.object(main_module, "seed_demo_data") as seed,
                ):
                    asyncio.run(run_lifespan())
                if already_seeded:
                    seed.assert_not_called()
                else:
                    seed.assert_called_once_with(
                        session_context.__enter__.return_value
                    )

    def test_financial_endpoints_return_200_with_demo_data_and_mocked_market_data(
        self,
    ) -> None:
        seed_demo_data(self.session, date(2026, 12, 13))
        portfolio = InvestmentPortfolioRead(
            asOfDate=date(2026, 12, 13),
            currentValueCents=0,
            totalGainLossCents=0,
            totalCostBasisCents=0,
            totalUnrealizedGainLossCents=0,
            totalReturnPercent=None,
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

        def override_session():
            yield self.session

        app.dependency_overrides[get_session] = override_session
        try:
            with patch("app.main.get_investment_portfolio", return_value=portfolio):
                config_status, config_body = asgi_get("/api/app-config")
                summary_status, _ = asgi_get("/api/wealth-summary")
                portfolio_status, _ = asgi_get("/api/investment-portfolio")
                self.assertEqual(config_status, 200)
                self.assertIn("demoMode", config_body)
                self.assertEqual(summary_status, 200)
                self.assertEqual(portfolio_status, 200)
        finally:
            app.dependency_overrides.pop(get_session, None)

