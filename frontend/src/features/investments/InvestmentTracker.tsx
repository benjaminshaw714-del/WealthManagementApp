import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import {
  createInvestmentTransaction,
  getInvestmentPortfolio,
  getInvestmentOptions,
  getInvestmentTransactions,
  uploadInvestmentCsv,
} from '../../api/wealth'
import { PeriodSelector } from '../../components/PeriodSelector'
import { TimeSeriesBarChart } from '../../components/TimeSeriesBarChart'
import { usePrivacyMode } from '../../context/usePrivacyMode'
import type {
  InvestmentOptions,
  InvestmentPortfolio,
  InvestmentTransaction,
  InvestmentTransactionDraft,
  PeriodOption,
} from '../../types/finance'
import { formatCurrency, formatExactCurrency, sensitiveDisplayText } from '../../types/finance'

type InvestmentState =
  | { status: 'loading' }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; transactions: InvestmentTransaction[]; requestKey: string }

type PortfolioState =
  | { status: 'loading'; requestKey: string }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; portfolio: InvestmentPortfolio; requestKey: string }

type DashboardView = 'cashflow' | 'portfolio'

type FormValues = {
  date: string
  account: string
  action: string
  symbol: string
  description: string
  quantity: string
  price: string
  fees: string
  amount: string
}

const emptyOptions: InvestmentOptions = {
  periods: [{ id: 'all', label: 'All time', kind: 'all' }],
  accounts: [],
  latestDate: null,
}
const noTransactions: InvestmentTransaction[] = []

function localDateValue() {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

function emptyForm(): FormValues {
  return {
    date: localDateValue(),
    account: '',
    action: 'Buy',
    symbol: '',
    description: '',
    quantity: '',
    price: '',
    fees: '',
    amount: '',
  }
}

function parseCents(value: string, allowNegative = false): number | null {
  const pattern = allowNegative ? /^-?\d+(?:\.\d{1,2})?$/ : /^\d+(?:\.\d{1,2})?$/
  if (!pattern.test(value)) return null
  const negative = value.startsWith('-')
  const [whole, fraction = ''] = (negative ? value.slice(1) : value).split('.')
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
  return Number.isSafeInteger(cents) ? (negative ? -cents : cents) : null
}

function parseDecimal(value: string): number | null {
  if (!value) return null
  if (!/^-?\d+(?:\.\d{1,8})?$/.test(value)) return Number.NaN
  const number = Number(value)
  return Number.isFinite(number) ? number : Number.NaN
}

function dateBounds(year: string, month: string) {
  if (year === 'all') return { startDate: null, endDate: null }
  const numericYear = Number(year)
  if (month === 'all') {
    return { startDate: `${year}-01-01`, endDate: `${year}-12-31` }
  }
  const numericMonth = Number(month)
  const lastDay = new Date(Date.UTC(numericYear, numericMonth, 0)).getUTCDate()
  return {
    startDate: `${year}-${month}-01`,
    endDate: `${year}-${month}-${lastDay}`,
  }
}

function formatDate(value: string) {
  return new Date(`${value}T00:00:00`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function formatQuantity(value: number | null) {
  if (value === null) return '—'
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 }).format(value)
}

function formatUnitPrice(value: number | null) {
  if (value === null) return '—'
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 8,
  }).format(value)
}

function formatPercent(value: number | null) {
  if (value === null || !Number.isFinite(value)) return '—'
  return `${value.toLocaleString('en-US', { maximumFractionDigits: 2 })}%`
}

export function InvestmentTracker({
  year,
  month,
  periodOptions,
  onYearChange,
  onMonthChange,
  reloadKey,
  onDataChanged,
}: {
  year: string
  month: string
  periodOptions: PeriodOption[]
  onYearChange: (year: string) => void
  onMonthChange: (month: string) => void
  reloadKey: number
  onDataChanged: () => void
}) {
  const [options, setOptions] = useState(emptyOptions)
  const [optionsError, setOptionsError] = useState('')
  const [account, setAccount] = useState('all')
  const [dashboardView, setDashboardView] = useState<DashboardView>('portfolio')
  const [state, setState] = useState<InvestmentState>({ status: 'loading' })
  const [portfolioState, setPortfolioState] = useState<PortfolioState>({
    status: 'loading',
    requestKey: '',
  })
  const [formOpen, setFormOpen] = useState(false)
  const [form, setForm] = useState<FormValues>(emptyForm)
  const [saving, setSaving] = useState(false)
  const [importing, setImporting] = useState(false)
  const [formError, setFormError] = useState('')
  const [message, setMessage] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    getInvestmentOptions(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setOptions(result)
          setOptionsError('')
          setAccount((current) => current === 'all' || result.accounts.includes(current) ? current : 'all')
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setOptionsError(error instanceof Error ? error.message : 'Could not load investment filters.')
        }
      })
    return () => controller.abort()
  }, [reloadKey])

  const bounds = useMemo(() => dateBounds(year, month), [month, year])
  const requestKey = `${year}:${month}:${bounds.startDate ?? 'all'}:${bounds.endDate ?? 'all'}:${account}:${reloadKey}`
  useEffect(() => {
    const controller = new AbortController()
    getInvestmentTransactions(bounds.startDate, bounds.endDate, account, controller.signal, year, month)
      .then((transactions) => {
        if (!controller.signal.aborted) setState({ status: 'ready', transactions, requestKey })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load investment transactions.',
            requestKey,
          })
        }
      })
    return () => controller.abort()
  }, [account, bounds.endDate, bounds.startDate, month, reloadKey, requestKey, year])

  const today = localDateValue()
  const portfolioEndDate = (bounds.endDate && bounds.endDate > today)
    ? today
    : bounds.endDate
  const portfolioRequestKey = `${year}:${month}:${bounds.startDate ?? 'all'}:${portfolioEndDate ?? 'all'}:${account}:${reloadKey}:${dashboardView}`
  useEffect(() => {
    if (dashboardView !== 'portfolio') return
    const controller = new AbortController()
    getInvestmentPortfolio(bounds.startDate, portfolioEndDate, account, controller.signal, year, month)
      .then((portfolio) => {
        if (!controller.signal.aborted) {
          setPortfolioState({ status: 'ready', portfolio, requestKey: portfolioRequestKey })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setPortfolioState({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load portfolio values.',
            requestKey: portfolioRequestKey,
          })
        }
      })
    return () => controller.abort()
  }, [account, bounds.startDate, dashboardView, month, portfolioEndDate, portfolioRequestKey, year])

  const currentState = 'requestKey' in state ? state.requestKey === requestKey : false
  const loading = state.status === 'loading' || !currentState
  const transactions = state.status === 'ready' && currentState ? state.transactions : noTransactions
  const currentPortfolioState = portfolioState.requestKey === portfolioRequestKey
    ? portfolioState
    : null
  const totalOutflows = transactions.reduce(
    (total, transaction) => total + (transaction.amountCents < 0 ? Math.abs(transaction.amountCents) : 0),
    0,
  )
  const totalInflows = transactions.reduce(
    (total, transaction) => total + (transaction.amountCents > 0 ? transaction.amountCents : 0),
    0,
  )
  const netCashFlow = totalInflows - totalOutflows
  const symbolCount = new Set(transactions.map((transaction) => transaction.symbol).filter(Boolean)).size
  const monthlyFlows = useMemo(() => {
    const totals = new Map<string, number>()
    for (const transaction of transactions) {
      const month = transaction.date.slice(0, 7)
      totals.set(month, (totals.get(month) ?? 0) + transaction.amountCents)
    }
    return [...totals].sort(([first], [second]) => first.localeCompare(second))
  }, [transactions])
  const actionFlows = useMemo(() => {
    const totals = new Map<string, number>()
    for (const transaction of transactions) {
      totals.set(transaction.action, (totals.get(transaction.action) ?? 0) + transaction.amountCents)
    }
    return [...totals].map(([action, amountCents]) => ({ action, amountCents }))
      .sort((first, second) => Math.abs(second.amountCents) - Math.abs(first.amountCents))
      .slice(0, 6)
  }, [transactions])
  const maxAction = Math.max(...actionFlows.map((item) => Math.abs(item.amountCents)), 0)

  function updateForm(field: keyof FormValues, value: string) {
    setForm((current) => ({ ...current, [field]: value }))
  }

  function transactionPayload(): InvestmentTransactionDraft | null {
    const amountCents = parseCents(form.amount, true)
    const quantity = parseDecimal(form.quantity)
    const price = parseDecimal(form.price)
    const feesCents = form.fees ? parseCents(form.fees) : null
    if (!form.account.trim() || !form.action.trim() || amountCents === null) {
      setFormError('Date, account, action, and a valid signed amount are required.')
      return null
    }
    if (Number.isNaN(quantity) || Number.isNaN(price) || (form.fees && feesCents === null)) {
      setFormError('Enter valid quantity, price, and fees. Quantity and price support up to eight decimal places.')
      return null
    }
    if (price !== null && price < 0) {
      setFormError('Price cannot be negative.')
      return null
    }
    return {
      date: form.date,
      account: form.account.trim(),
      action: form.action.trim(),
      symbol: form.symbol.trim() || null,
      description: form.description.trim(),
      quantity,
      price,
      feesCents,
      amountCents,
    }
  }

  async function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError('')
    setMessage('')
    const payload = transactionPayload()
    if (!payload) return
    setSaving(true)
    try {
      await createInvestmentTransaction(payload)
      setMessage('Investment transaction saved.')
      setForm(emptyForm())
      onDataChanged()
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Could not save this transaction.')
    } finally {
      setSaving(false)
    }
  }

  async function importCsv(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setImporting(true)
    setFormError('')
    setMessage('')
    try {
      const result = await uploadInvestmentCsv(file)
      setMessage(`Imported ${result.rowsImported.toLocaleString()} transactions from ${result.filename}.`)
      onDataChanged()
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Could not import this CSV.')
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="dashboard investment-tracker">
      <header className="module-heading">
        <div>
          <p className="module-eyebrow">YOUR FINANCES</p>
          <h1>Investments</h1>
          <p className="module-description">
            {dashboardView === 'cashflow'
              ? 'Track brokerage activity and review investment cash flows.'
              : 'Track the market value and performance of your investments.'}
          </p>
        </div>
        <div className="investment-view-switch" role="group" aria-label="Investment dashboard">
          <button
            type="button"
            className={dashboardView === 'cashflow' ? 'selected' : ''}
            aria-pressed={dashboardView === 'cashflow'}
            onClick={() => setDashboardView('cashflow')}
          >
            Cash flow
          </button>
          <button
            type="button"
            className={dashboardView === 'portfolio' ? 'selected' : ''}
            aria-pressed={dashboardView === 'portfolio'}
            onClick={() => setDashboardView('portfolio')}
          >
            Portfolio value
          </button>
        </div>
      </header>

      <section className="flow-card investment-module-card">
        <div className="investment-toolbar">
          <div className="investment-filters">
            <PeriodSelector
              year={year}
              month={month}
              options={periodOptions}
              onYearChange={onYearChange}
              onMonthChange={onMonthChange}
            />
            <label className="account-picker">
              <span>Account:</span>
              <span className="visually-hidden">Filter by investment account</span>
              <select value={account} onChange={(event) => setAccount(event.target.value)}>
                <option value="all">All accounts</option>
                {options.accounts.map((item) => <option value={item} key={item}>{item}</option>)}
              </select>
              <span className="select-chevron" aria-hidden="true">⌄</span>
            </label>
          </div>
          <button className="add-expense-button" type="button" onClick={() => { setFormOpen(true); setFormError(''); setMessage('') }}>
            <span aria-hidden="true">+</span> Add investment
          </button>
        </div>

        {optionsError && <p className="table-error" role="alert">Could not load investment filters: {optionsError}</p>}
        {message && <p className="investment-message" role="status">{message}</p>}
        {dashboardView === 'cashflow' && loading && <p className="dashboard-message" role="status">Loading investment activity…</p>}
        {dashboardView === 'cashflow' && state.status === 'error' && currentState && (
          <div className="dashboard-error" role="alert">
            <p>Could not load investment data: {state.message}</p>
            <button type="button" onClick={onDataChanged}>Try again</button>
          </div>
        )}
        {dashboardView === 'cashflow' && !loading && state.status === 'ready' && currentState && (
          <>
            <div className="investment-dashboard">
              <div className="investment-metrics">
                <article className="investment-metric-card"><span>Cash outflows</span><strong data-sensitive>{formatExactCurrency(totalOutflows)}</strong><small>Purchases and other debits</small></article>
                <article className="investment-metric-card"><span>Cash inflows</span><strong data-sensitive>{formatExactCurrency(totalInflows)}</strong><small>Sales, distributions, and credits</small></article>
                <article className="investment-metric-card"><span>Net cash flow</span><strong data-sensitive className={netCashFlow < 0 ? 'negative-value' : ''}>{formatExactCurrency(netCashFlow)}</strong><small>Inflows minus outflows</small></article>
                <article className="investment-metric-card"><span>Activity</span><strong>{transactions.length.toLocaleString()}</strong><small>{symbolCount} symbols in this period</small></article>
              </div>
              <div className="investment-data-note">
                Cash flow reflects transaction activity, not market performance or account value.
              </div>
              <div className="investment-chart-grid">
                <TimeSeriesBarChart
                  key={`${year}-${month}`}
                  values={monthlyFlows.map(([period, valueCents]) => ({ period, valueCents }))}
                  year={year}
                  month={month}
                  title="Investment cash flow"
                  description="Net transaction activity; negative values are outflows"
                  emptyMessage="Import transactions to see cash flow by month."
                  positiveColor="#6ea87e"
                  negativeColor="#d39273"
                  className="investment-chart-card"
                  ariaLabel="Monthly net investment cash flow"
                />
                <section className="investment-chart-card">
                  <div className="expense-chart-heading"><div><h2>Activity by action</h2><p>Net amount for each transaction action</p></div></div>
                  <div className="investment-action-bars">
                    {actionFlows.map((item) => (
                      <div className="subcategory-bar-row" key={item.action}>
                        <div className="subcategory-bar-label"><span>{item.action}</span><strong data-sensitive>{formatExactCurrency(item.amountCents)}</strong></div>
                        <div className="subcategory-bar-track"><span className={item.amountCents >= 0 ? 'investment-inflow-bar' : 'investment-outflow-bar'} style={{ width: `${maxAction ? Math.abs(item.amountCents) / maxAction * 100 : 0}%` }} /></div>
                      </div>
                    ))}
                    {actionFlows.length === 0 && <p className="chart-empty">Action totals will appear after import.</p>}
                  </div>
                </section>
              </div>
              <section className="investment-recent-card">
                <div className="expense-chart-heading"><div><h2>Recent transactions</h2><p>Latest activity for the selected filters</p></div></div>
                {transactions.length > 0 ? (
                  <div className="expense-table-scroll">
                    <table className="expense-table investment-table">
                      <thead><tr><th>Date</th><th>Account</th><th>Action</th><th>Symbol</th><th>Description</th><th className="amount-column">Quantity</th><th className="amount-column">Price</th><th className="amount-column">Fees</th><th className="amount-column">Amount</th></tr></thead>
                      <tbody>
                        {transactions.slice(0, 12).map((transaction) => (
                          <tr key={transaction.id}>
                            <td>{formatDate(transaction.date)}</td><td>{transaction.account}</td><td>{transaction.action}</td><td>{transaction.symbol ?? '—'}</td>
                            <td className="description-cell">{transaction.description || '—'}</td><td className="amount-column">{formatQuantity(transaction.quantity)}</td>
                            <td className="amount-column">{formatUnitPrice(transaction.price)}</td><td className="amount-column">{transaction.feesCents === null ? '—' : formatExactCurrency(transaction.feesCents)}</td>
                            <td className={`amount-column ${transaction.amountCents < 0 ? 'negative-value' : ''}`}>{formatExactCurrency(transaction.amountCents)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : <p className="chart-empty">No investment activity for this period. Add a transaction or import a CSV.</p>}
              </section>
            </div>
          </>
        )}
        {dashboardView === 'portfolio' && (!currentPortfolioState || currentPortfolioState.status === 'loading') && (
          <p className="dashboard-message" role="status">Loading historical prices and portfolio values…</p>
        )}
        {dashboardView === 'portfolio' && currentPortfolioState?.status === 'error' && (
          <div className="dashboard-error" role="alert">
            <p>Could not load portfolio values: {currentPortfolioState.message}</p>
            <button type="button" onClick={onDataChanged}>Try again</button>
          </div>
        )}
        {dashboardView === 'portfolio' && currentPortfolioState?.status === 'ready' && (
          <PortfolioDashboard portfolio={currentPortfolioState.portfolio} />
        )}
      </section>

      {formOpen && (
        <div className="dialog-backdrop" onMouseDown={(event) => {
          if (event.target === event.currentTarget && !saving && !importing) setFormOpen(false)
        }}>
          <section className="investment-dialog" role="dialog" aria-modal="true" aria-labelledby="investment-dialog-title">
            <header className="expense-dialog-header">
              <div><p className="expense-dialog-eyebrow">INVESTMENT TRACKER</p><h2 id="investment-dialog-title">Add investment transaction</h2></div>
              <button className="dialog-close" type="button" onClick={() => setFormOpen(false)} aria-label="Close investment form" disabled={saving || importing}>×</button>
            </header>
            <form className="investment-form" onSubmit={(event) => void submitForm(event)}>
              <label className="expense-field"><span>Date</span><input type="date" value={form.date} onChange={(event) => updateForm('date', event.target.value)} required /></label>
              <label className="expense-field"><span>Account</span><input value={form.account} onChange={(event) => updateForm('account', event.target.value)} list="investment-account-options" maxLength={160} required /><datalist id="investment-account-options">{options.accounts.map((item) => <option value={item} key={item} />)}</datalist></label>
              <label className="expense-field"><span>Action</span><input value={form.action} onChange={(event) => updateForm('action', event.target.value)} maxLength={160} placeholder="Buy, Dividend, Transfer…" required /></label>
              <label className="expense-field"><span>Symbol (optional)</span><input value={form.symbol} onChange={(event) => updateForm('symbol', event.target.value)} maxLength={40} placeholder="e.g. VT" /></label>
              <label className="expense-field investment-description-field"><span>Description</span><textarea value={form.description} onChange={(event) => updateForm('description', event.target.value)} maxLength={2000} /></label>
              <label className="expense-field"><span>Quantity (optional)</span><input data-sensitive inputMode="decimal" value={form.quantity} onChange={(event) => updateForm('quantity', event.target.value)} placeholder="Shares or units" /></label>
              <label className="expense-field"><span>Price per unit (optional)</span><input data-sensitive inputMode="decimal" value={form.price} onChange={(event) => updateForm('price', event.target.value)} placeholder="$0.00" /></label>
              <label className="expense-field"><span>Fees &amp; commission (optional)</span><input data-sensitive inputMode="decimal" value={form.fees} onChange={(event) => updateForm('fees', event.target.value)} placeholder="$0.00" /></label>
              <label className="expense-field"><span>Signed amount ($)</span><input data-sensitive inputMode="decimal" value={form.amount} onChange={(event) => updateForm('amount', event.target.value)} placeholder="Negative for cash outflow" required /></label>
              {formError && <p className="form-message form-error investment-form-full" role="alert">{formError}</p>}
              <p className="csv-import-hint investment-form-full">Amounts use the signed cash-flow convention: cash outflows are negative and inflows are positive. Portfolio valuation uses ticker symbols and share quantities for security positions.</p>
              <footer className="expense-form-actions investment-form-full">
                <input ref={fileInput} className="visually-hidden" type="file" accept=".csv,text/csv" onChange={(event) => void importCsv(event)} aria-label="Choose investment CSV file" />
                <button className="import-csv-button" type="button" onClick={() => fileInput.current?.click()} disabled={saving || importing}>{importing ? 'Importing CSV…' : 'Import CSV'}</button>
                <button className="cancel-button" type="button" onClick={() => setFormOpen(false)} disabled={saving || importing}>Close</button>
                <button className="save-expense-button" type="submit" disabled={saving || importing}>{saving ? 'Saving…' : 'Save transaction'}</button>
              </footer>
            </form>
          </section>
        </div>
      )}
    </div>
  )
}

function PortfolioDashboard({ portfolio }: { portfolio: InvestmentPortfolio }) {
  const { privacyMode } = usePrivacyMode()
  const values = portfolio.history.map((point) => point.valueCents)
  const rawMinimum = Math.min(...values, 0)
  const rawMaximum = Math.max(...values, 0)
  const flatPadding = rawMinimum === rawMaximum ? Math.max(Math.abs(rawMinimum) * 0.05, 100) : 0
  const minimum = rawMinimum - flatPadding
  const maximum = rawMaximum + flatPadding
  const valueRange = maximum - minimum || 1
  const chartLeft = 88
  const chartRight = 780
  const chartTop = 32
  const chartBottom = 182
  const chartPoints = portfolio.history.map((point, index) => {
    const x = portfolio.history.length < 2
      ? (chartLeft + chartRight) / 2
      : chartLeft + (index / (portfolio.history.length - 1)) * (chartRight - chartLeft)
    const y = chartBottom - ((point.valueCents - minimum) / valueRange) * (chartBottom - chartTop)
    return { ...point, x, y }
  })
  const line = chartPoints.map((point) => `${point.x},${point.y}`).join(' ')
  const yTicks = Array.from({ length: 5 }, (_, index) => {
    const fraction = index / 4
    return {
      value: maximum - fraction * valueRange,
      y: chartTop + fraction * (chartBottom - chartTop),
    }
  })
  const xTickCount = Math.min(5, chartPoints.length)
  const xTicks = Array.from({ length: xTickCount }, (_, index) => {
    const pointIndex = Math.round(index * (chartPoints.length - 1) / Math.max(xTickCount - 1, 1))
    return chartPoints[pointIndex]
  })
  const gainClass = portfolio.totalGainLossCents < 0 ? 'negative-value' : ''
  const unrealizedClass = portfolio.totalUnrealizedGainLossCents < 0 ? 'negative-value' : ''

  return (
    <div className="investment-dashboard">
      <div className="investment-metrics">
        <article className="investment-metric-card">
          <span>Portfolio value</span>
          <strong data-sensitive>{formatExactCurrency(portfolio.currentValueCents)}</strong>
          <small>As of {formatDate(portfolio.asOfDate)}</small>
        </article>
        <article className="investment-metric-card">
          <span>Cost basis</span>
          <strong data-sensitive>{formatExactCurrency(portfolio.totalCostBasisCents)}</strong>
          <small>Average-cost basis of current positions</small>
        </article>
        <article className="investment-metric-card">
          <span>Unrealized gain / loss</span>
          <strong data-sensitive className={unrealizedClass}>{formatExactCurrency(portfolio.totalUnrealizedGainLossCents)}</strong>
          <small>Market value less cost basis</small>
        </article>
      </div>

      <div className="investment-return-metrics">
        <article className="investment-metric-card">
          <span>
            Portfolio Return (TWR){' '}
            <button
              type="button"
              className="investment-info-button"
              aria-label="About time-weighted return"
              title="Time-weighted return: measures investment performance independent of deposit timing, directly comparable to the S&P 500"
            >
              i
            </button>
          </span>
          <strong data-sensitive className={portfolio.timeWeightedReturnPercent !== null && portfolio.timeWeightedReturnPercent < 0 ? 'negative-value' : ''}>
            {formatPercent(portfolio.timeWeightedReturnPercent)}
          </strong>
          <small>
            {portfolio.annualizedTimeWeightedReturnPercent === null
              ? 'Cumulative time-weighted return for selected period'
              : <>Annualized TWR: <span data-sensitive>{formatPercent(portfolio.annualizedTimeWeightedReturnPercent)}</span></>}
          </small>
        </article>
        <article className="investment-metric-card">
          <span>S&amp;P 500 Return</span>
          <strong data-sensitive className={portfolio.benchmarkReturnPercent !== null && portfolio.benchmarkReturnPercent < 0 ? 'negative-value' : ''}>
            {formatPercent(portfolio.benchmarkReturnPercent)}
          </strong>
          <small>^SP500TR total-return benchmark</small>
        </article>
        <article className="investment-metric-card">
          <span>
            Personal Return (XIRR){' '}
            <button
              type="button"
              className="investment-info-button"
              aria-label="About personal return (XIRR)"
              title="Money-weighted annualized return: reflects the actual return experienced by your deposited dollars"
            >
              i
            </button>
          </span>
          <strong data-sensitive className={portfolio.annualizedReturnPercent !== null && portfolio.annualizedReturnPercent < 0 ? 'negative-value' : ''}>
            {formatPercent(portfolio.annualizedReturnPercent)}
          </strong>
          <small>Money-weighted annualized return</small>
        </article>
        <article className="investment-metric-card">
          <span>Total Gain / Loss</span>
          <strong data-sensitive className={gainClass}>{formatExactCurrency(portfolio.totalGainLossCents)}</strong>
          <small>For the selected period</small>
        </article>
      </div>

      <div className="investment-data-note">
        Market values use Yahoo Finance closing prices and include tracked security positions only; cash balances and unpriced assets are not included.
        {portfolio.unpricedSymbols.length > 0 && (
          <span className="unpriced-symbol-note"> Prices unavailable for: {portfolio.unpricedSymbols.join(', ')}. Totals are incomplete.</span>
        )}
      </div>

      <div className="investment-chart-grid">
        <section className="investment-chart-card portfolio-value-chart-card">
          <div className="expense-chart-heading">
            <div><h2>Portfolio value over time</h2><p>Monthly market value of tracked holdings</p></div>
          </div>
          {chartPoints.length > 0 ? (
            <div className="monthly-chart-scroll">
              <svg className="portfolio-value-chart" viewBox="0 0 800 260" role="img" aria-label="Portfolio market value over time">
                {yTicks.map((tick) => (
                  <g key={tick.y}>
                    <line x1={chartLeft} y1={tick.y} x2={chartRight} y2={tick.y} className="portfolio-chart-gridline" />
                    <line x1={chartLeft - 5} y1={tick.y} x2={chartLeft} y2={tick.y} className="portfolio-chart-tick" />
                    <text x={chartLeft - 10} y={tick.y + 3} textAnchor="end" className="portfolio-chart-tick-label" data-sensitive aria-hidden={privacyMode}>
                      {sensitiveDisplayText(formatCurrency(Math.round(tick.value)), privacyMode)}
                    </text>
                  </g>
                ))}
                <line x1={chartLeft} y1={chartTop} x2={chartLeft} y2={chartBottom} className="monthly-axis" />
                <line x1={chartLeft} y1={chartBottom} x2={chartRight} y2={chartBottom} className="monthly-axis" />
                <polyline points={line} className="portfolio-value-line" />
                {chartPoints.map((point) => (
                  <circle key={point.date} cx={point.x} cy={point.y} r="3" className="portfolio-value-point">
                    <title>{privacyMode ? `${formatDate(point.date)}: portfolio value hidden` : `${formatDate(point.date)}: ${formatExactCurrency(point.valueCents)}`}</title>
                  </circle>
                ))}
                {xTicks.map((point, index) => (
                  <g key={point.date}>
                    <line x1={point.x} y1={chartBottom} x2={point.x} y2={chartBottom + 5} className="portfolio-chart-tick" />
                    <text
                      x={point.x}
                      y={chartBottom + 20}
                      textAnchor={index === 0 ? 'start' : index === xTicks.length - 1 ? 'end' : 'middle'}
                      className="monthly-label"
                    >
                      {formatDate(point.date)}
                    </text>
                  </g>
                ))}
                <text x={(chartLeft + chartRight) / 2} y="246" textAnchor="middle" className="portfolio-chart-axis-title">Date</text>
                <text
                  x="20"
                  y={(chartTop + chartBottom) / 2}
                  transform={`rotate(-90 20 ${(chartTop + chartBottom) / 2})`}
                  textAnchor="middle"
                  className="portfolio-chart-axis-title"
                >
                  Portfolio value (USD)
                </text>
              </svg>
            </div>
          ) : <p className="chart-empty">Add or import transactions with ticker symbols to see portfolio value.</p>}
        </section>
      </div>

      <div className="portfolio-allocation-grid">
        <PortfolioAllocationCard title="Allocation by market cap" allocations={portfolio.marketCapAllocation} />
        <PortfolioAllocationCard title="Allocation by geography" allocations={portfolio.geographyAllocation} />
      </div>

      <section className="investment-recent-card portfolio-holdings-card">
        <div className="expense-chart-heading">
          <div><h2>Holdings at period end</h2><p>Current positions at the end of the selected period</p></div>
        </div>
        {portfolio.holdings.length > 0 ? (
          <div className="expense-table-scroll">
            <table className="expense-table portfolio-holdings-table">
              <thead><tr><th>Symbol</th><th className="amount-column">Quantity</th><th className="amount-column">Price</th><th className="amount-column">Market value</th><th className="amount-column">Cost basis</th><th className="amount-column">Unrealized gain / loss</th></tr></thead>
              <tbody>
                {portfolio.holdings.map((holding) => (
                  <tr key={holding.symbol}>
                    <td>{holding.symbol}</td>
                    <td className="amount-column">{formatQuantity(holding.quantity)}</td>
                    <td className="amount-column">{formatUnitPrice(holding.price)}</td>
                    <td className="amount-column">{holding.marketValueCents === null ? '—' : formatExactCurrency(holding.marketValueCents)}</td>
                    <td className="amount-column">{formatExactCurrency(holding.costBasisCents)}</td>
                    <td className={`amount-column ${holding.unrealizedGainLossCents !== null && holding.unrealizedGainLossCents < 0 ? 'negative-value' : ''}`}>{holding.unrealizedGainLossCents === null ? '—' : formatExactCurrency(holding.unrealizedGainLossCents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="chart-empty">No priced security positions for this account and period.</p>}
      </section>
    </div>
  )
}

const allocationColors = ['#4f8d68', '#79a878', '#b6a36a', '#7297a8', '#b47b65']

function allocationSlicePath(start: number, end: number) {
  const center = 70
  const outerRadius = 56
  const innerRadius = 34
  const angle = (fraction: number) => fraction * Math.PI * 2 - Math.PI / 2
  const point = (radius: number, fraction: number) => ({
    x: center + Math.cos(angle(fraction)) * radius,
    y: center + Math.sin(angle(fraction)) * radius,
  })
  const outerStart = point(outerRadius, start)
  const outerEnd = point(outerRadius, end)
  const innerEnd = point(innerRadius, end)
  const innerStart = point(innerRadius, start)
  const largeArc = end - start > 0.5 ? 1 : 0

  if (end - start >= 0.999999) {
    const outerMiddle = point(outerRadius, start + 0.5)
    const innerMiddle = point(innerRadius, start + 0.5)
    return [
      `M ${outerStart.x} ${outerStart.y}`,
      `A ${outerRadius} ${outerRadius} 0 1 1 ${outerMiddle.x} ${outerMiddle.y}`,
      `A ${outerRadius} ${outerRadius} 0 1 1 ${outerEnd.x} ${outerEnd.y}`,
      `L ${innerEnd.x} ${innerEnd.y}`,
      `A ${innerRadius} ${innerRadius} 0 1 0 ${innerMiddle.x} ${innerMiddle.y}`,
      `A ${innerRadius} ${innerRadius} 0 1 0 ${innerStart.x} ${innerStart.y}`,
      'Z',
    ].join(' ')
  }

  return [
    `M ${outerStart.x} ${outerStart.y}`,
    `A ${outerRadius} ${outerRadius} 0 ${largeArc} 1 ${outerEnd.x} ${outerEnd.y}`,
    `L ${innerEnd.x} ${innerEnd.y}`,
    `A ${innerRadius} ${innerRadius} 0 ${largeArc} 0 ${innerStart.x} ${innerStart.y}`,
    'Z',
  ].join(' ')
}

function PortfolioAllocationCard({
  title,
  allocations,
}: {
  title: string
  allocations: InvestmentPortfolio['marketCapAllocation']
}) {
  const { privacyMode } = usePrivacyMode()
  const [activeCategory, setActiveCategory] = useState<string | null>(null)
  const totalValue = allocations.reduce((total, allocation) => total + allocation.marketValueCents, 0)
  const chartAllocations = allocations.map((allocation, index) => {
    const fraction = totalValue > 0 ? allocation.marketValueCents / totalValue : 0
    const start = totalValue > 0
      ? allocations.slice(0, index).reduce((sum, previous) => sum + previous.marketValueCents, 0) / totalValue
      : 0
    return {
      ...allocation,
      color: allocationColors[index % allocationColors.length],
      fraction,
      path: allocationSlicePath(start, start + fraction),
    }
  })
  const activeAllocation = chartAllocations.find((allocation) => allocation.category === activeCategory)

  return (
    <section
      className="investment-chart-card portfolio-allocation-card"
      onMouseLeave={() => setActiveCategory(null)}
    >
      <div className="expense-chart-heading"><div><h2>{title}</h2><p>Share of priced portfolio market value</p></div></div>
      <div className="portfolio-allocation-content">
        <svg className="portfolio-allocation-donut" viewBox="0 0 140 140" role="group" aria-label={`${title} donut chart`}>
          {totalValue > 0 ? chartAllocations.filter((allocation) => allocation.fraction > 0).map((allocation) => (
            <path
              key={allocation.category}
              d={allocation.path}
              fill={allocation.color}
              className="portfolio-allocation-slice"
              tabIndex={0}
              role="button"
              aria-label={privacyMode
                ? `${allocation.category}: percentage hidden`
                : `${allocation.category}: ${allocation.percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}%`}
              onMouseEnter={() => setActiveCategory(allocation.category)}
              onFocus={() => setActiveCategory(allocation.category)}
              onBlur={() => setActiveCategory(null)}
            />
          )) : <circle cx="70" cy="70" r="45" className="portfolio-allocation-empty" />}
          <text x="70" y="66" textAnchor="middle" className="portfolio-allocation-total-label">Total</text>
          <text x="70" y="82" textAnchor="middle" className="portfolio-allocation-total-value" data-sensitive aria-hidden={privacyMode}>
            {sensitiveDisplayText(formatExactCurrency(totalValue), privacyMode)}
          </text>
        </svg>
        <div className="portfolio-allocation-legend">
          {chartAllocations.map((allocation) => (
            <button
              type="button"
              className="portfolio-allocation-legend-item"
              key={allocation.category}
              aria-label={privacyMode
                ? `${allocation.category}: allocation percentage hidden`
                : `${allocation.category}: ${allocation.percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}%`}
              onMouseEnter={() => setActiveCategory(allocation.category)}
              onFocus={() => setActiveCategory(allocation.category)}
              onBlur={() => setActiveCategory(null)}
            >
              <span className="portfolio-allocation-swatch" style={{ backgroundColor: allocation.color }} />
              <span>{allocation.category}</span>
              <strong data-sensitive>{allocation.percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}%</strong>
            </button>
          ))}
        </div>
      </div>
      {activeAllocation && (
        <div
          className="portfolio-allocation-tooltip"
          role="tooltip"
          aria-label={privacyMode ? `${activeAllocation.category}: allocation values hidden` : undefined}
        >
          <strong>{activeAllocation.category}</strong>
          <span data-sensitive>{formatExactCurrency(activeAllocation.marketValueCents)} · {activeAllocation.percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}% of portfolio</span>
          {activeAllocation.positions.length > 0 ? (
            <ul>
              {activeAllocation.positions.map((position) => (
                <li key={position.symbol}>
                  <span>{position.symbol}</span>
                  <strong data-sensitive>{formatExactCurrency(position.marketValueCents)} · {position.percentOfPortfolio.toLocaleString('en-US', { maximumFractionDigits: 1 })}%</strong>
                </li>
              ))}
            </ul>
          ) : <small>No priced positions in this category.</small>}
        </div>
      )}
    </section>
  )
}
