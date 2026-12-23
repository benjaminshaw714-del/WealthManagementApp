# Wealth Management frontend

React + TypeScript frontend for the Wealth Management app. Dashboard data comes
from the FastAPI backend; the frontend no longer contains local finance demo
data.

## Run the connected app

From the repository root, start the backend in one terminal:

    cd backend
    source .venv/bin/activate
    uvicorn app.main:app --reload

In another terminal, from the repository root:

    cd frontend
    npm run dev

Vite serves the frontend and proxies `/api` requests to the backend. The app loads summary and history data when it starts and whenever the shared
Year and Month selectors change. Choose **All Years** with a specific month to
compare that calendar month across years. If the API is unavailable, the
dashboard shows an error with a retry button.

The **Overview** aggregates saved income, expense, tax, and investment
transactions; legacy `test_monthly_records` data is not visualized. Its Sankey
shows Taxes as a separate outflow alongside Expenses. `DashboardSummary`
includes separate `taxes` and `taxCents` fields, contribution and withdrawal
totals from signed `transfer` transactions, end-of-period `portfolioValueCents`,
and `investmentGainLossCents`, along with `savingsRatePercent`,
`effectiveTaxRatePercent`, and `previousPeriodComparison`. Buys, sells, and dividends are not cash-tank
contributions or withdrawals. Its mass balance is:

```text
Cash retained = income - expenses - taxes - contributions + withdrawals
Reactor change = contributions - withdrawals + investment gain/loss
Total wealth change = income - expenses - taxes + investment gain/loss
```

The Overview KPI strip displays savings rate (investment contributions divided
by income), effective tax rate, and wealth change above the Sankey, Tank, and
Wealth History visualizations. For a selected year it compares the same month or full year
with the prior year (respecting the Include estimates toggle); All Years has no
comparison. Rate deltas are percentage points, while dollar metric deltas are
percent changes from the absolute prior-period values.

The Sankey's Investments outflow represents contributions only, while
withdrawals enter available cash as a separate source. The Tank view shows the
Cash Tank and Investment Reactor, including portfolio value and period gain or
loss. If Yahoo Finance lookups fail completely, Overview still loads with the
dividend/fee fallback and an investment valuation warning; partially unpriced
holdings are omitted from market value and reported in the warning. The line
chart continues to require portfolio history.

The sidebar modules are **Overview**, **Income**, **Expenses**, **Taxes**, and
**Investments**. Each module shares the same Year and Month selectors.

Use the sidebar's **Privacy Mode** toggle or press **Shift+P** to blur financial
figures across the app. The preference is saved in `localStorage` as
`privacyMode`; the shortcut is ignored while editing an input, textarea, or
select. SVG financial labels use masked glyphs as an extra safeguard against
browser-specific SVG blur behavior; dates, category labels, and chart shapes
remain visible. When the
backend is configured with `DEMO_MODE=true`, the sidebar displays a **Demo
Mode** badge and serves synthetic data from its isolated demo database.

Select **Expenses** in the sidebar to open the expense module. Its
**Dashboard** view summarizes saved expenses by broad category, subcategory,
and month. Select a row in **Spending by category** to view the selected
category's subcategory amounts and percentage breakdown. Its **Table** view
sorts transactions and supports editing them,
and its Categories tab lets you rename categories and subcategories. The
**Add expenses** form supports either a single date or spreading a total
evenly over an inclusive month range, with a live monthly preview. Remainder
cents go to the last month, and all generated rows are saved in one
transaction. Deleting records is intentionally not part of this draft.

The form's **Import CSV** button accepts UTF-8 CSV files with `Date`, `Broad
Category`, `Subcategory`, `Description`, and `Amount` columns. Dates need a
day; supported formats and import safeguards are documented in the backend
README.

Select **Income** to enter and review gross income. Its dashboard
summarizes transactions by category and month, and its sortable table supports
editing saved entries. Estimated rows have an **Estimated** badge and can be
promoted to actual in the edit form. **Add income** supports either a single calendar date
or an inclusive month range; spread totals are divided evenly in cents, with
any remainder assigned to the last month. The form can mark rows as estimated
and replace existing estimates for that category and period when actuals are
entered. **Forecast from prior year** copies prior-year transactions into the
target year with an optional percentage adjustment. Income entries are saved through the
`GET /api/income-categories`, `GET /api/incomes`, `POST /api/incomes`, and
`PUT /api/incomes/{income_id}` endpoints, with forecasts sent to
`POST /api/incomes/forecast`. Income is entered manually; there is no
tax-document parsing or delete workflow.

Select **Taxes** to enter estimated or confirmed tax payments. Starter
categories are offered alongside custom categories. Its
dashboard summarizes payments by category and month, and its table supports
editing and promoting estimated entries to actuals. The add form supports
single-date and spread-across-months entries with a live monthly preview,
estimate replacement, and the same **Forecast from prior year** action as
Income. Tax payments appear as a distinct outflow in the Overview.

Expenses, Income, Taxes, and Investment Cash flow share a responsive
time-series bar chart. It selects monthly or yearly aggregation from the
shared Year and Month filters, supports signed investment cash flows, and
offers a Yearly/Monthly toggle for multi-year all-month views. Axis labels,
gridlines, and hover tooltips are shared across these dashboards.

The Overview's **Include estimates** toggle controls whether estimated
income and tax rows affect summary totals and wealth history. It is on by
default; the dashboard notes when estimates are included.

Select **Investments** in the sidebar to open the investment module. Its
**Portfolio value** dashboard is the default view and shows historical market
values, portfolio cost basis, unrealized gain/loss, and S&P 500 period return.
Market-cap and geography allocation summaries are calculated from Yahoo Finance
metadata and common-fund fallbacks, and appear as donut charts with category
legends. Hovering or keyboard-focusing a slice or legend item shows its total
value, percentage, and sorted constituent positions with their value and share
of the priced portfolio. The holdings table includes cost basis and unrealized
gain/loss per position. Total gain/loss is end value minus opening value plus
signed period investment cash flows, including dividends and fees; net invested
excludes dividend cash flows, so total return does not treat paid dividends as
reduced invested capital. Annualized return is money-weighted XIRR. The S&P 500
benchmark uses the dividend-inclusive `^SP500TR` total-return index, falling
back to `^GSPC` only if unavailable, and anchors to the last trading close
before the period start (or the first close on/after when no prior close exists).
Portfolio Return (TWR) is shown beside the S&P 500 return for a deposit-timing-
independent comparison; Personal Return (XIRR) appears beside total dollar gain
or loss. TWR chains daily-price returns across subperiods split at external
priced-position flows, includes cash dividends net of fees, and annualizes only
when the active invested span is at least 365 days. Reinvested DRIP purchases
remain in the valued holdings rather than counting as external deposits.
The **Cash flow** tab remains available for signed transaction inflows/outflows.
Both views filter by the shared Year and Month selectors and account, and the
module provides an **Add investment** form with CSV import. Brokerage tickers
such as `BRKB`, `BRK.B`, and `BF.B` are mapped to Yahoo Finance symbols for price
lookup without changing the saved transaction symbol.
Investment CSV imports accept raw Charles Schwab and Fidelity exports directly,
as well as cleaned files with `Date`, `Account`, `Action`, `Symbol`,
`Description`, `Quantity`, `Price`, `Fees & Comm`, and `Amount` columns.
Schwab uploads use `Taxable Brokerage` as their default account; Fidelity
account names are retained. The backend maps brokerage actions and expands
Fidelity 403(b)/401(a) contribution and dividend rows into transaction pairs.
