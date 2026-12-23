import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { forecastIncome, getIncomeCategories, getIncomes, updateIncome } from '../../api/wealth'
import { PeriodSelector } from '../../components/PeriodSelector'
import { TimeSeriesBarChart } from '../../components/TimeSeriesBarChart'
import { usePrivacyMode } from '../../context/usePrivacyMode'
import { formatExactCurrency } from '../../types/finance'
import type {
  IncomeRecord,
  IncomeUpdateDraft,
  PeriodId,
  PeriodOption,
} from '../../types/finance'
import { IncomeEntryDialog } from './IncomeEntryDialog'
import { ForecastDialog } from '../ForecastDialog'

type IncomeState =
  | { status: 'loading' }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; incomes: IncomeRecord[]; categories: string[]; requestKey: string }

type SortKey = 'date' | 'category' | 'description' | 'amountCents'
type EditDraft = Omit<IncomeUpdateDraft, 'amountCents'> & { amount: string }

const chartColors = ['#4c9365', '#75ad83', '#d59a70', '#9c8ac8', '#71a7b3', '#d3b55e', '#c87969', '#7994c0']

function amountToCents(value: string) {
  if (!/^\d+(?:\.\d{1,2})?$/.test(value)) return null
  const [whole, fraction = ''] = value.split('.')
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
  return Number.isSafeInteger(cents) && cents > 0 ? cents : null
}

function dateLabel(value: string) {
  return new Date(`${value}T00:00:00`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

export function IncomeTracker({
  year,
  month,
  period,
  periodOptions,
  onYearChange,
  onMonthChange,
  reloadKey,
  onDataChanged,
}: {
  year: string
  month: string
  period: PeriodId
  periodOptions: PeriodOption[]
  onYearChange: (year: string) => void
  onMonthChange: (month: string) => void
  reloadKey: number
  onDataChanged: () => void
}) {
  const [view, setView] = useState<'table' | 'dashboard'>('dashboard')
  const [state, setState] = useState<IncomeState>({ status: 'loading' })
  const [dialogOpen, setDialogOpen] = useState(false)
  const [forecastOpen, setForecastOpen] = useState(false)
  const [sortKey, setSortKey] = useState<SortKey>('date')
  const [sortAscending, setSortAscending] = useState(false)
  const [editId, setEditId] = useState<number | null>(null)
  const [draft, setDraft] = useState<EditDraft | null>(null)
  const [savingId, setSavingId] = useState<number | null>(null)
  const [editError, setEditError] = useState('')
  const requestKey = `${year}:${month}:${reloadKey}`

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      getIncomes(year, month, controller.signal),
      getIncomeCategories(controller.signal),
    ])
      .then(([incomes, categories]) => {
        if (!controller.signal.aborted) setState({ status: 'ready', incomes, categories, requestKey })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load income.',
            requestKey,
          })
        }
      })
    return () => controller.abort()
  }, [month, reloadKey, requestKey, year])

  const sortedIncomes = useMemo(() => {
    if (state.status !== 'ready') return []
    return [...state.incomes].sort((a, b) => {
      const first = a[sortKey] ?? ''
      const second = b[sortKey] ?? ''
      const comparison = typeof first === 'number' && typeof second === 'number'
        ? first - second
        : String(first).localeCompare(String(second), undefined, { numeric: true, sensitivity: 'base' })
      return (sortAscending ? comparison : -comparison) || b.id - a.id
    })
  }, [sortAscending, sortKey, state])

  function beginEdit(income: IncomeRecord) {
    setEditId(income.id)
    setDraft({
      date: income.date,
      category: income.category,
      description: income.description,
      amount: (income.amountCents / 100).toFixed(2),
      is_estimated: income.is_estimated,
    })
    setEditError('')
  }

  async function saveIncome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (editId === null || !draft) return
    const amountCents = amountToCents(draft.amount)
    if (!amountCents || !draft.category.trim()) {
      setEditError('Enter a valid amount and category.')
      return
    }
    setSavingId(editId)
    setEditError('')
    try {
      await updateIncome(editId, {
        date: draft.date,
        category: draft.category.trim(),
        description: draft.description?.trim() || null,
        amountCents,
        is_estimated: draft.is_estimated,
      })
      setEditId(null)
      setDraft(null)
      onDataChanged()
    } catch (error) {
      setEditError(error instanceof Error ? error.message : 'Could not save this income.')
    } finally {
      setSavingId(null)
    }
  }

  function requestSort(key: SortKey) {
    if (sortKey === key) setSortAscending((current) => !current)
    else {
      setSortKey(key)
      setSortAscending(key !== 'date')
    }
  }

  const ready = state.status === 'ready' && state.requestKey === requestKey
  const stateRequestKey = 'requestKey' in state ? state.requestKey : null
  const loading = state.status === 'loading' || stateRequestKey !== requestKey

  return (
    <div className="dashboard expense-tracker income-tracker">
      <header className="module-heading">
        <div>
          <p className="module-eyebrow">YOUR FINANCES</p>
          <h1>Income</h1>
          <p className="module-description">Explore and manage your gross income.</p>
        </div>
      </header>

      <section className="flow-card expense-module-card">
        <div className="expense-toolbar">
          <div className="expense-toolbar-actions">
            <button className="add-expense-button" type="button" onClick={() => setDialogOpen(true)}>
              <span aria-hidden="true">+</span> Add income
            </button>
            <button className="secondary-action-button" type="button" onClick={() => setForecastOpen(true)}>
              Forecast from prior year
            </button>
            <PeriodSelector
              year={year}
              month={month}
              options={periodOptions}
              onYearChange={onYearChange}
              onMonthChange={onMonthChange}
            />
          </div>
          <div className="view-switch" role="group" aria-label="Income view">
            <button type="button" className={view === 'table' ? 'selected' : ''} onClick={() => setView('table')} aria-pressed={view === 'table'}>
              <span aria-hidden="true">▦</span> Table
            </button>
            <button type="button" className={view === 'dashboard' ? 'selected' : ''} onClick={() => setView('dashboard')} aria-pressed={view === 'dashboard'}>
              <span aria-hidden="true">◔</span> Dashboard
            </button>
          </div>
        </div>

        {loading && <p className="dashboard-message" role="status">Loading income data…</p>}
        {state.status === 'error' && state.requestKey === requestKey && (
          <div className="dashboard-error" role="alert">
            <p>Could not load income: {state.message}</p>
            <button type="button" onClick={onDataChanged}>Try again</button>
          </div>
        )}
        {ready && view === 'dashboard' && <IncomeDashboard incomes={state.incomes} year={year} month={month} />}
        {ready && view === 'table' && (
          <div className="expense-table-content">
            <div className="table-summary">
              <span>{state.incomes.length.toLocaleString()} transactions in this period</span>
              <span>Amounts in USD · Select a row to edit</span>
            </div>
            {editError && <p className="table-error" role="alert">{editError}</p>}
            <div className="expense-table-scroll">
              <table className="expense-table income-table">
                <thead>
                  <tr>
                    {([
                      ['date', 'Date'],
                      ['category', 'Category'],
                      ['description', 'Description'],
                      ['amountCents', 'Amount'],
                    ] as [SortKey, string][]).map(([key, label]) => (
                      <th key={key} scope="col" className={key === 'amountCents' ? 'amount-column' : ''}>
                        <button type="button" onClick={() => requestSort(key)} aria-label={`Sort by ${label}`}>
                          {label}{sortKey === key ? <span aria-hidden="true">{sortAscending ? ' ↑' : ' ↓'}</span> : <span className="sort-hint" aria-hidden="true"> ↕</span>}
                        </button>
                      </th>
                    ))}
                    <th scope="col"><span className="visually-hidden">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {sortedIncomes.map((income) => (
                    <tr key={income.id}>
                      {editId === income.id && draft ? (
                        <td colSpan={5}>
                          <form className="expense-row-edit income-row-edit" onSubmit={(event) => void saveIncome(event)}>
                            <label><span>Date</span><input type="date" value={draft.date} onChange={(event) => setDraft({ ...draft, date: event.target.value })} required /></label>
                            <label><span>Category</span>
                              <input list="income-edit-categories" value={draft.category} onChange={(event) => setDraft({ ...draft, category: event.target.value })} maxLength={100} required />
                              <datalist id="income-edit-categories">{state.categories.map((category) => <option value={category} key={category} />)}</datalist>
                            </label>
                            <label><span>Description</span><input value={draft.description ?? ''} onChange={(event) => setDraft({ ...draft, description: event.target.value })} maxLength={1000} /></label>
                            <label><span>Amount ($)</span><input data-sensitive inputMode="decimal" value={draft.amount} onChange={(event) => setDraft({ ...draft, amount: event.target.value })} required /></label>
                            <label className="estimate-option"><input type="checkbox" checked={draft.is_estimated} onChange={(event) => setDraft({ ...draft, is_estimated: event.target.checked })} /><span>Estimated</span></label>
                            <div className="row-edit-actions">
                              <button className="small-primary-button" type="submit" disabled={savingId === income.id}>{savingId === income.id ? 'Saving…' : 'Save'}</button>
                              <button className="small-secondary-button" type="button" onClick={() => { setEditId(null); setDraft(null); setEditError('') }}>Cancel</button>
                            </div>
                          </form>
                        </td>
                      ) : (
                        <>
                          <td>{dateLabel(income.date)}</td>
                          <td><span className="category-chip">{income.category}</span>{income.is_estimated && <span className="estimated-badge">Estimated</span>}</td>
                          <td className="description-cell">{income.description || '—'}</td>
                          <td className="amount-column">{formatExactCurrency(income.amountCents)}</td>
                          <td className="row-action-cell"><button type="button" className="text-action" onClick={() => beginEdit(income)}>Edit</button></td>
                        </>
                      )}
                    </tr>
                  ))}
                  {sortedIncomes.length === 0 && <tr><td className="empty-table" colSpan={5}>No income found for this period. Add income to get started.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <footer className="flow-card-footer">
          <span className="data-note"><span className="info-mark">i</span> Income data from your SQLite database. Income is recorded gross.</span>
        </footer>
      </section>
      {dialogOpen && (
        <IncomeEntryDialog
          period={period}
          periodOptions={periodOptions}
          onClose={() => setDialogOpen(false)}
          onSaved={onDataChanged}
        />
      )}
      {forecastOpen && (
        <ForecastDialog
          title="Income"
          onForecast={forecastIncome}
          onClose={() => setForecastOpen(false)}
          onSaved={onDataChanged}
        />
      )}
    </div>
  )
}

function IncomeDashboard({ incomes, year, month }: { incomes: IncomeRecord[]; year: string; month: string }) {
  const { privacyMode } = usePrivacyMode()
  const total = incomes.reduce((sum, income) => sum + income.amountCents, 0)
  const categoryTotals = useMemo(() => {
    const totals = new Map<string, number>()
    for (const income of incomes) totals.set(income.category, (totals.get(income.category) ?? 0) + income.amountCents)
    return [...totals].map(([category, amountCents]) => ({ category, amountCents }))
      .sort((a, b) => b.amountCents - a.amountCents)
  }, [incomes])
  const monthlyTotals = useMemo(() => {
    const totals = new Map<string, number>()
    for (const income of incomes) {
      const month = income.date.slice(0, 7)
      totals.set(month, (totals.get(month) ?? 0) + income.amountCents)
    }
    return [...totals].sort(([first], [second]) => first.localeCompare(second))
  }, [incomes])
  const gradient = useMemo(() => {
    if (total === 0) return '#e8ede8 0% 100%'
    let cursor = 0
    return categoryTotals.map((item, index) => {
      const start = cursor
      cursor += item.amountCents / total * 100
      return `${chartColors[index % chartColors.length]} ${start}% ${cursor}%`
    }).join(', ')
  }, [categoryTotals, total])
  const average = incomes.length ? Math.round(total / incomes.length) : 0
  const highestCategory = categoryTotals[0]

  return (
    <div className="expense-dashboard">
      <div className="expense-metrics">
        <article className="expense-metric-card"><span>Total gross income</span><strong data-sensitive>{formatExactCurrency(total)}</strong><small>For the selected period</small></article>
        <article className="expense-metric-card"><span>Transactions</span><strong>{incomes.length.toLocaleString()}</strong><small>Recorded income entries</small></article>
        <article className="expense-metric-card"><span>Average entry</span><strong data-sensitive>{formatExactCurrency(average)}</strong><small>Across this period</small></article>
        <article className="expense-metric-card"><span>Top category</span><strong>{highestCategory?.category ?? '—'}</strong><small data-sensitive>{highestCategory ? formatExactCurrency(highestCategory.amountCents) : 'No income yet'}</small></article>
      </div>

      <div className="expense-chart-grid income-chart-grid">
        <section className="expense-chart-card category-chart-card">
          <div className="expense-chart-heading"><div><h2>Income by category</h2><p>Share of gross income</p></div></div>
          <div className="category-chart-content">
            <div className="expense-donut" role="img" aria-label={privacyMode ? 'Income by category; values hidden' : `Income by category, total ${formatExactCurrency(total)}`} style={{ background: `conic-gradient(${gradient})` }}>
              <div><span>Total income</span><strong data-sensitive>{formatExactCurrency(total)}</strong></div>
            </div>
            <ul className="category-legend">
              {categoryTotals.map((item, index) => (
                <li key={item.category}>
                  <span className="legend-dot" style={{ backgroundColor: chartColors[index % chartColors.length] }} />
                  <span className="legend-name">{item.category}</span>
                  <strong data-sensitive>{formatExactCurrency(item.amountCents)}</strong>
                  <small data-sensitive>{total ? Math.round(item.amountCents / total * 100) : 0}%</small>
                </li>
              ))}
              {categoryTotals.length === 0 && <li className="chart-empty">No income in this period.</li>}
            </ul>
          </div>
        </section>

        <TimeSeriesBarChart
          key={`${year}-${month}`}
          values={monthlyTotals.map(([period, valueCents]) => ({ period, valueCents }))}
          year={year}
          month={month}
          title="Income over time"
          description="Gross income totals"
          emptyMessage="Monthly income will appear here."
          positiveColor="#57936a"
          ariaLabel="Gross income over time"
        />
      </div>
    </div>
  )
}
