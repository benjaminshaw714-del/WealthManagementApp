# Wealth Management API

A small FastAPI and SQLite backend that serves the same summary shape as the
React app's `DashboardSummary`. The React app fetches its data from this API.

## Set up

From this directory, create and activate a virtual environment, then install
the requirements:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
uvicorn app.main:app --reload
```

The API uses `Databases.sqlite3` in this directory. On startup, SQLAlchemy
creates any missing tables. In normal mode, income, expenses, and investments
come from their transaction tables without generated demo financial records.
The database, CSV files, and virtual environment are ignored by Git.

To run the API with isolated sample data, set `DEMO_MODE=true` (or `1`); the
backend then uses `demo.sqlite3` instead of `Databases.sqlite3` and seeds it
with three calendar years of sample income, expenses, taxes, and investment
activity on first startup only. Values such as `TRUE` are also accepted.
Unset `DEMO_MODE` or set it to another value to use the normal database.

Start the demo server directly with:

```bash
DEMO_MODE=true uvicorn app.main:app --reload
```

The demo seeder always targets `demo.sqlite3`, independently of the
`DEMO_MODE` environment variable:

```bash
python scripts/seed_demo_data.py
python scripts/seed_demo_data.py --reset
```

Running it again leaves existing transactions unchanged. `--reset` clears
demo transaction/import records and regenerates the sample data; it does not
access `Databases.sqlite3`. `GET /api/app-config` reports whether demo mode is
active as `{"demoMode": true}` or `{"demoMode": false}`.

On startup, the API also renames the legacy `monthly_records` table to
`test_monthly_records` if needed. This is a SQLite table rename, so the existing
rows are preserved. If both table names exist, startup stops with an error
rather than guessing which data to use.
Startup safely adds the non-null `is_estimated` flag to existing
`income_transactions` and `tax_transactions` tables, defaulting existing rows
to confirmed (`false`) without changing their other data.

## Endpoint

```text
GET /api/wealth-summary
GET /api/app-config
GET /api/wealth-summary?period=2026
GET /api/wealth-summary?period=2026-06
GET /api/wealth-summary?year=2026&month=06
GET /api/wealth-summary?year=all&month=06
GET /api/wealth-summary?include_estimated=false
GET /api/wealth-history
GET /api/wealth-history?period=2026-06
GET /api/wealth-history?year=all&month=06
GET /api/wealth-history?period=2026-06&include_estimated=false
GET /api/period-options?year=all&month=all
GET /api/taxes
GET /api/tax-categories
POST /api/taxes
PUT /api/taxes/{tax_id}
POST /api/taxes/forecast
GET /api/investment-options
GET /api/investments?year=2025&month=all&account=Brokerage
GET /api/investment-portfolio?year=2025&month=all&account=Brokerage
POST /api/investments
POST /api/investments/import
```

The summary and history endpoints accept `year=all|YYYY` and
`month=all|MM`; both default to `all`. A selected month with `year=all`
filters that calendar month across every year. `wealth-history` returns one
same-month comparison point per year for this selection, with cumulative wealth
through each point. A selected year and month returns cumulative monthly points
from January through the selected month. The older `period=all|ytd|YYYY|YYYY-MM`
parameter remains supported when `year` and `month` are omitted; `ytd` uses the
latest calendar year present in income, tax, expense, or investment
transactions. `include_estimated` defaults to `true`; set it to `false` to omit
estimated income and tax entries from summary totals and wealth history.
`includesEstimatedData` indicates whether the summary contains at least one
estimate. `/api/period-options` accepts the same optional year/month query
parameters and returns the available years and legacy period options. Amounts
are integer cents.
A successful response has the same keys as the frontend `DashboardSummary`:

```json
{
  "income": [],
  "expenses": [],
  "taxes": [],
  "investments": [],
  "incomeCents": 0,
  "expenseCents": 0,
  "taxCents": 0,
  "investmentCents": 0,
  "investmentContributionsCents": 0,
  "investmentWithdrawalsCents": 0,
  "portfolioValueCents": 0,
  "investmentGainLossCents": 0,
  "retainedCents": 0,
  "fundingGapCents": 0,
  "wealthCents": 0,
  "savingsRatePercent": null,
  "effectiveTaxRatePercent": null,
  "previousPeriodComparison": null,
  "includesEstimatedData": false,
  "investmentDataWarning": null
}
```

`savingsRatePercent` is `investment contributions / income * 100`, and
`effectiveTaxRatePercent` is `taxes / income * 100`; both are `null` when
income is zero or negative. For a selected calendar year, the summary also
includes `previousPeriodComparison` against the same month or full year one
year earlier, using the same `include_estimated` setting. It supplies
`comparisonLabel`, percent deltas for income, expenses, taxes, and wealth
change, plus percentage-point deltas for the two rates. Dollar percent deltas
use the absolute prior-period value as the denominator and are `null` when
that baseline is zero. All Years summaries have a `null` comparison.

Legacy rows in `test_monthly_records` are preserved for compatibility but are
not used by wealth summaries, history, or period options.

`investmentContributionsCents` is the sum of positive `transfer` rows for the
selected period; `investmentWithdrawalsCents` is the absolute sum of negative
`transfer` rows. Trades, dividends, and fees do not count as contributions or
withdrawals. `investmentCents` remains an alias for contributions.
`portfolioValueCents` is the end-of-period value of priced holdings, and
`investmentGainLossCents` is period market gain/loss plus cash and reinvested
dividends less fees. If all market-price lookups fail, the summary still loads,
reports zero portfolio value, falls back to dividends less fees, and sets
`investmentDataWarning`. If only some holdings are unpriced, the valuation
includes priced holdings only and reports the unpriced symbols in the warning.

The wealth-history endpoint returns cumulative monthly wealth-change points
used by the line chart, calculated as income minus expenses and taxes plus
investment gain/loss. `expenses` and `taxes` are separate summary lists and
totals. The two-vessel mass balance is:

```text
Cash retained = income - expenses - taxes - contributions + withdrawals
Reactor change = contributions - withdrawals + investment gain/loss
Total wealth change = income - expenses - taxes + investment gain/loss
```

Investment contributions and withdrawals cancel from total wealth; trades
remain inside the investment reactor. Retained cash may be negative when the
cash tank has a funding shortfall; `fundingGapCents` reports the amount needed
to balance the Sankey flow.
For a selected year and month, it returns points from January through that
month. For a selected month across all years, it returns one cumulative point
for that month in each year. These points are cumulative change, not total net
worth.
The `investments` breakdown lists positive contributions by account.
`retainedCents` follows the Cash Tank equation above. When expenses, taxes, and
contributions exceed income plus withdrawals, `fundingGapCents` reports the
difference so the Sankey can balance without inflating the Total income node.

Interactive API documentation is available at `/docs`.

## Expense entry API

The database also stores expense transactions, plus broad categories and their
subcategories. On first startup, the API seeds Housing, Food, Transportation,
Health, Entertainment, Travel, and Philanthropy with starter subcategories.
Categories and subcategories can be added through the API.

```text
GET  /api/expense-categories
POST /api/expense-categories
PATCH /api/expense-categories/{category_id}
POST /api/expense-categories/{category_id}/subcategories
PATCH /api/expense-subcategories/{subcategory_id}
GET  /api/expenses?year=2026&month=all&limit=25000
POST /api/expenses
PUT  /api/expenses/{expense_id}
POST /api/expenses/import
```

Expense dates are ISO `YYYY-MM-DD` dates. The optional `start_date` and
`end_date` filters are inclusive; optional `year` and `month` filters support
the same all-years/specific-month comparisons used by the dashboard. Results
are newest first and limited to 100 by default (up to 25,000). Amounts are
stored as integer cents. The Expenses table uses `PUT /api/expenses/{expense_id}`
to edit a transaction and
the category/subcategory `PATCH` endpoints to rename taxonomy entries without
changing their IDs or losing their associated transactions.

`POST /api/expenses` accepts the existing single-date payload or an inclusive
`start_month` / `end_month` range with `subcategory_id` (and optional
`broad_category_id`), `description`, and `amount_cents`. Both modes validate
the selected subcategory/category relationship. Spread totals must include at
least one cent per month; they are divided evenly, with remainder cents on the
last month. All rows are inserted in one transaction. Single-date POST
responses remain one expense object; spread responses are a list of rows.
CSV import, list, and edit behavior are unchanged. Expense totals come only
from saved expense transactions.

## Income entry API

The Income module stores gross-income transactions in
`income_transactions`. Starter categories are Salary, Bonus, Interest, Tax
Refund, Side Income, and Other; categories used by saved transactions are
included automatically. Income is entered manually; document parsing and
deletion are not supported.

```text
GET  /api/income-categories
GET  /api/incomes?year=2026&month=all&limit=25000
POST /api/incomes
PUT  /api/incomes/{income_id}
POST /api/incomes/forecast
```

Income dates use ISO `YYYY-MM-DD`; list date filters are inclusive and results
are newest first. Optional `year` and `month` filters can be combined with date
filters. The list limit defaults to 100 and supports up to 25,000 transactions.
Amounts are positive integer cents; request bodies accept
`amountCents` (frontend convention) or `amount_cents`.

Create a single-date transaction with:

```json
{
  "date": "2026-06-15",
  "category": "Salary",
  "description": "June payroll",
  "amountCents": 480000,
  "is_estimated": false,
  "replace_estimated": false
}
```

To enter an annual or period total while retaining monthly chart values, submit
an inclusive month range instead:

```json
{
  "start_month": "2026-01",
  "end_month": "2026-12",
  "category": "Salary",
  "description": "Annual salary",
  "amountCents": 12000000,
  "is_estimated": false,
  "replace_estimated": false
}
```

Both flags default to `false`. When `replace_estimated` is true, the API
replaces matching estimated rows for the category and calendar month (single
date) or inclusive month range (spread), then inserts the new row(s) in the
same transaction. Confirmed rows and other categories are never removed.
Responses contain `records` and `replaced_count`. A spread
creates one transaction on the first of each month. The total is divided
evenly in cents, with any remainder assigned to the final month; totals must
provide at least one cent for every month. The full range is committed in one
database transaction. Wealth visualizations use saved transactions only;
legacy `test_monthly_records` rows are ignored.

The prior-year forecast endpoint accepts
`source_year`, `target_year`, `adjustment_percent` (default `0`), and
`replace_existing_estimates` (default `true`). For each category, actual source
rows are preferred; categories with no actuals fall back to their estimates.
Dates are shifted to the target year, with February 29 clamped to February 28
when necessary. Amounts are rounded to cents and new rows are marked
estimated. Replacing a forecast deletes only estimated rows in the target
year. The response includes `created_count` and `replaced_count`.

## Tax entry API

Tax payments are stored in `tax_transactions`, separate from living expenses.
Starter categories are Federal Income Tax, State Income Tax, Social Security
(FICA), Medicare, Local Tax, Property Tax, Estimated / Capital Gains, and
Other; categories used by saved transactions are included automatically.
Amounts are positive integer cents and tax transactions are a separate
WealthSummary outflow.

```text
GET  /api/tax-categories
GET  /api/taxes?year=2026&month=all&limit=25000
POST /api/taxes
PUT  /api/taxes/{tax_id}
POST /api/taxes/forecast
```

The tax list accepts optional inclusive date bounds and the same optional
`year` and `month` filters as the income list.

Tax create requests use the same single-date or `start_month` / `end_month`
payload shapes as income (without the estimate fields if not needed). The
shared month-spreading utility validates inclusive ranges, preserves the exact
cent total, and assigns any remainder to the final month. Forecasts use the
same prior-year selection and estimate replacement rules. Confirmed rows are
never automatically deleted.

### Importing an expense CSV

The **Import CSV** button in the Add expense dialog uploads a CSV to
`POST /api/expenses/import`. The API endpoint and command-line utility share
the same parser and database transaction logic. The entire CSV is validated
before anything is written. Missing broad categories and subcategories are
created, while existing names are matched case-insensitively. Re-uploading the
exact same file is blocked to help prevent accidental duplicates.

Use UTF-8 CSV with a header row containing these columns:

```csv
Date,Broad Category,Subcategory,Description,Amount
7/15/2025,Housing,Rent,Monthly rent,1800.00
7/19/2025,Food,Groceries,"Market, weekly shop",86.42
```

Dates must include a day (`YYYY-MM-DD` or `M/D/YYYY`). Amounts are positive
dollars with up to two decimals; currency symbols and correctly grouped
thousands commas are accepted. Each CSV is limited to 25,000 expense rows and
10 MB. Year-only and month-only dates are not supported because expenses
currently require a complete date.

The same importer can be run from the `backend` directory:

```bash
source .venv/bin/activate
python scripts/import_expenses.py /path/to/expenses.csv
```

Back up `Databases.sqlite3` before a large import. If any row is invalid, the
import reports its CSV row number and adds nothing from the file. An unchanged
file cannot be imported again; a changed file can, so review corrected or
overlapping spreadsheets carefully.

## Investment transaction import

The Investments module saves manual transactions and imports CSVs through
`POST /api/investments/import`. Transactions are stored in the
`investment_transactions` table in `Databases.sqlite3`; imported-file hashes
are recorded in `investment_csv_imports`.

`POST /api/investments/import` first detects and cleans raw Charles Schwab and
Fidelity brokerage exports, then runs the existing transaction validator. It
also accepts already-cleaned CSVs. Schwab rows default to the account
`Taxable Brokerage`; clients may override this with the optional
`default_account` form field. Fidelity rows retain the exported account name.
The cleaner accepts Fidelity headers such as `Run Date`, `Price ($)`,
`Amount ($)`, `Commission ($)`, and `Fees ($)`, and removes settlement dates,
account numbers, type, accrued interest, and invalid-date/blank-account footer
rows.

Schwab actions are normalized to the application's standard action values.
Fidelity brokerage actions such as `YOU BOUGHT`, `YOU SOLD`, `REINVESTMENT`,
`CASH CONTRIBUTION`, and `DIVIDEND RECEIVED` are normalized as well; dividends
are marked as reinvested when a matching reinvestment exists on the same date,
account, and symbol. Fidelity 403(b)/401(a) contribution and dividend rows are
split into matching transfer/buy or DRIP-dividend/DRIP-buy pairs. Blank fund
symbols use the editable `FIDELITY_FUND_TICKER_MAP` in
`app/investment_csv_cleaner.py`.

The normalized transaction schema is:

```csv
Date,Account,Action,Symbol,Description,Quantity,Price,Fees & Comm,Amount
7/24/25,Brokerage,Buy,VT,Purchase shares,2.5,120.12345678,1.00,-301.31
```

For direct CSV imports outside the API, use this normalized schema.
`Date`/`Run Date`, `Account`, and `Action` are required. The cleaned action
values `buy`, `sell`, `cash_income_dividend`, `drip_dividend`, `drip_buy`,
`transfer`, `fee_tax`, and `split` are preserved as supplied. A blank amount is
treated as zero for `split` (and legacy `Stock Split` or `Security Transfer`)
events. A blank description is allowed, as in transfer rows from Fidelity.
`Description`, `Amount`, `Symbol`, `Quantity`, `Price`, `Fees & Comm`, and
unrecognized extra columns may be blank or omitted, but an amount is required
for every action other than split and the legacy non-cash actions. Spreadsheet
error values such as `#DIV/0!` in numeric fields are treated as missing values.
Dates need a day (`YYYY-MM-DD` or `M/D/YY` / `M/D/YYYY`). Amounts are signed
cash flows: enter cash outflows as negative and inflows as positive. Fees are
non-negative dollars; currency symbols, commas in thousands, and parentheses
for negative amounts are accepted. Unit price and quantity support up to eight
decimal places. Action text and descriptions are preserved as supplied. The
entire file is validated before any rows are saved; files are limited to 25,000 rows
and 10 MB, and exact-file re-imports are rejected. The duplicate check does
not detect overlapping rows in a modified or partial CSV, so check for overlap
before importing a replacement file. API duplicate detection hashes the
original uploaded bytes, not the normalized output.

The Investments module switches between a transaction cash-flow dashboard and
a portfolio-value dashboard (the portfolio view opens by default). The portfolio
endpoint uses Yahoo Finance daily closing prices, share quantities from buy,
sell, DRIP-buy, and signed security-transfer transactions, and Yahoo Finance
split ratios to create monthly historical market values and holdings summaries.
It reports market value, total cost basis, unrealized gain/loss, period gain/loss,
time-weighted portfolio return, annualized money-weighted XIRR, and S&P 500
period return.
Average cost basis increases on buys and DRIP buys and is reduced proportionally
on sales and transfers out. Incoming security transfers use their supplied
amount or unit price when available; without either, their cost basis is treated
as zero. Yahoo Finance ticker normalization maps brokerage aliases such as
`BRKB`, `BRK.B`, and `BF.B` to Yahoo symbols such as `BRK-B` and `BF-B` without
changing the raw transaction symbol.

Current priced holdings are grouped by market-cap and geography allocation.
Yahoo Finance ticker/fund metadata is cached in memory; editable fallback
classifications for common total-market, international, S&P 500, and 403(b)
institutional funds are defined in `app/portfolio_service.py`. Tickers without
Yahoo Finance price history are listed in `unpricedSymbols`; displayed portfolio
totals are then incomplete. Cash balances and transactions without a priced
security position are not included in portfolio market value or allocation.
Each allocation bucket includes its priced positions, sorted by market value,
with each position's value and percentage of total priced portfolio value.
The frontend renders these buckets as donut charts with legends and position
details on hover or keyboard focus.

For the selected period, total gain/loss is end value minus opening value plus
signed investment cash flows, including dividends and fees. Net invested is
opening value less period cash flows excluding `cash_income_dividend` and
`drip_dividend`; total return is total gain/loss divided by net invested.
Annualized return is a money-weighted XIRR. The S&P 500 comparison uses the
`^SP500TR` total-return index (including reinvested dividends), falling back to
`^GSPC` only when `^SP500TR` has no available prices. Its starting close is the
last trading close strictly before the period start; if none exists, the first
close on or after the start is used.

The portfolio also reports cumulative time-weighted return (TWR), which chains
daily-price subperiod returns split at external priced-position flows (buys,
sells, and signed security transfers). Subperiods start after a flow and end
before the next flow; cash dividends and fees are treated as return, while DRIP
buys remain invested holdings rather than external deposits. Annualized TWR is
reported only when the active invested span is at least 365 days. TWR is
independent of deposit timing and is intended for comparison with the
time-weighted S&P 500 benchmark; XIRR remains the money-weighted personal return.

The portfolio endpoint accepts optional inclusive `start_date` and `end_date`
filters, `year` and `month` selectors, and an optional account name. A month
selected across all years displays a portfolio history point for that month in
each year and values holdings as of the latest matching month. The transaction
list also accepts `year` and `month` filters; `year=all&month=MM` selects the
same month across years. Historical holdings before `start_date` are included
to calculate the portfolio's opening value. Price data is fetched from Yahoo
Finance when requested; an unavailable price service returns an API error.

## Run the frontend with the API

Start this backend on port `8000`, then start the React app from `frontend`
with `npm run dev`. Vite proxies `/api` requests to the backend during
development.