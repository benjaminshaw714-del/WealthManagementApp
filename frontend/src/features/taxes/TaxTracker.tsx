import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { forecastTaxes, getTaxes, updateTax } from '../../api/wealth'
import { PeriodSelector } from '../../components/PeriodSelector'
import { TimeSeriesBarChart } from '../../components/TimeSeriesBarChart'
import { formatExactCurrency } from '../../types/finance'
import type { PeriodId, PeriodOption, TaxRecord, TaxUpdateDraft } from '../../types/finance'
import { ForecastDialog } from '../ForecastDialog'
import { TaxEntryDialog } from './TaxEntryDialog'

type TaxState =
  | { status: 'loading' }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; records: TaxRecord[]; requestKey: string }

type SortKey = 'date' | 'category' | 'description' | 'amountCents'
type EditDraft = Omit<TaxUpdateDraft, 'amountCents'> & { amount: string }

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

export function TaxTracker({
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
  const [view, setView] = useState<'dashboard' | 'table'>('dashboard')
  const [state, setState] = useState<TaxState>({ status: 'loading' })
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
    getTaxes(year, month, controller.signal)
      .then((records) => {
        if (!controller.signal.aborted) setState({ status: 'ready', records, requestKey })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load tax entries.',
            requestKey,
          })
        }
      })
    return () => controller.abort()
  }, [month, requestKey, year])

  const sortedRecords = useMemo(() => {
    if (state.status !== 'ready') return []
    return [...state.records].sort((a, b) => {
      const first = a[sortKey] ?? ''
      const second = b[sortKey] ?? ''
      const comparison = typeof first === 'number' && typeof second === 'number'
        ? first - second
        : String(first).localeCompare(String(second), undefined, { numeric: true, sensitivity: 'base' })
      return (sortAscending ? comparison : -comparison) || b.id - a.id
    })
  }, [sortAscending, sortKey, state])

  function beginEdit(record: TaxRecord) {
    setEditId(record.id)
    setDraft({
      date: record.date,
      category: record.category,
      description: record.description,
      amount: (record.amountCents / 100).toFixed(2),
      is_estimated: record.is_estimated,
    })
    setEditError('')
  }

  async function saveTax(event: FormEvent<HTMLFormElement>) {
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
      await updateTax(editId, {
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
      setEditError(error instanceof Error ? error.message : 'Could not save this tax entry.')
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
  const loading = state.status === 'loading' || ('requestKey' in state && state.requestKey !== requestKey)

  return (
    <div className="dashboard expense-tracker income-tracker">
      <header className="module-heading">
        <div><p className="module-eyebrow">YOUR FINANCES</p><h1>Taxes</h1><p className="module-description">Track estimated and actual tax payments.</p></div>
      </header>
      <section className="flow-card expense-module-card">
        <div className="expense-toolbar">
          <div className="expense-toolbar-actions">
            <button className="add-expense-button" type="button" onClick={() => setDialogOpen(true)}><span aria-hidden="true">+</span> Add tax</button>
            <button className="secondary-action-button" type="button" onClick={() => setForecastOpen(true)}>Forecast from prior year</button>
            <PeriodSelector
              year={year}
              month={month}
              options={periodOptions}
              onYearChange={onYearChange}
              onMonthChange={onMonthChange}
            />
          </div>
          <div className="view-switch" role="group" aria-label="Tax view">
            <button type="button" className={view === 'table' ? 'selected' : ''} onClick={() => setView('table')} aria-pressed={view === 'table'}>▦ Table</button>
            <button type="button" className={view === 'dashboard' ? 'selected' : ''} onClick={() => setView('dashboard')} aria-pressed={view === 'dashboard'}>◔ Dashboard</button>
          </div>
        </div>
        {loading && <p className="dashboard-message" role="status">Loading tax data…</p>}
        {state.status === 'error' && state.requestKey === requestKey && <div className="dashboard-error" role="alert"><p>Could not load taxes: {state.message}</p><button type="button" onClick={onDataChanged}>Try again</button></div>}
        {ready && view === 'dashboard' && <TaxDashboard records={state.records} year={year} month={month} />}
        {ready && view === 'table' && (
          <div className="expense-table-content">
            <div className="table-summary"><span>{state.records.length.toLocaleString()} transactions in this period</span><span>Amounts in USD · Select a row to edit</span></div>
            {editError && <p className="table-error" role="alert">{editError}</p>}
            <div className="expense-table-scroll">
              <table className="expense-table income-table">
                <thead><tr>{([
                  ['date', 'Date'], ['category', 'Category'], ['description', 'Description'], ['amountCents', 'Amount'],
                ] as [SortKey, string][]).map(([key, label]) => <th key={key} scope="col" className={key === 'amountCents' ? 'amount-column' : ''}><button type="button" onClick={() => requestSort(key)}>{label}{sortKey === key ? (sortAscending ? ' ↑' : ' ↓') : ' ↕'}</button></th>)}<th scope="col"><span className="visually-hidden">Actions</span></th></tr></thead>
                <tbody>
                  {sortedRecords.map((record) => (
                    <tr key={record.id}>
                      {editId === record.id && draft ? (
                        <td colSpan={5}>
                          <form className="expense-row-edit income-row-edit" onSubmit={(event) => void saveTax(event)}>
                            <label><span>Date</span><input type="date" value={draft.date} onChange={(event) => setDraft({ ...draft, date: event.target.value })} required /></label>
                            <label><span>Category</span><input value={draft.category} onChange={(event) => setDraft({ ...draft, category: event.target.value })} maxLength={100} required /></label>
                            <label><span>Description</span><input value={draft.description ?? ''} onChange={(event) => setDraft({ ...draft, description: event.target.value })} maxLength={1000} /></label>
                            <label><span>Amount ($)</span><input data-sensitive inputMode="decimal" value={draft.amount} onChange={(event) => setDraft({ ...draft, amount: event.target.value })} required /></label>
                            <label className="estimate-option"><input type="checkbox" checked={draft.is_estimated} onChange={(event) => setDraft({ ...draft, is_estimated: event.target.checked })} /><span>Estimated</span></label>
                            <div className="row-edit-actions"><button className="small-primary-button" type="submit" disabled={savingId === record.id}>{savingId === record.id ? 'Saving…' : 'Save'}</button><button className="small-secondary-button" type="button" onClick={() => { setEditId(null); setDraft(null); setEditError('') }}>Cancel</button></div>
                          </form>
                        </td>
                      ) : (
                        <>
                          <td>{dateLabel(record.date)}</td><td><span className="category-chip">{record.category}</span>{record.is_estimated && <span className="estimated-badge">Estimated</span>}</td><td className="description-cell">{record.description || '—'}</td><td className="amount-column">{formatExactCurrency(record.amountCents)}</td><td className="row-action-cell"><button type="button" className="text-action" onClick={() => beginEdit(record)}>Edit</button></td>
                        </>
                      )}
                    </tr>
                  ))}
                  {sortedRecords.length === 0 && <tr><td className="empty-table" colSpan={5}>No tax entries for this period. Add a tax entry to get started.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <footer className="flow-card-footer"><span className="data-note"><span className="info-mark">i</span> Tax payments are included as outflows in the Overview.</span></footer>
      </section>
      {dialogOpen && <TaxEntryDialog period={period} periodOptions={periodOptions} onClose={() => setDialogOpen(false)} onSaved={onDataChanged} />}
      {forecastOpen && <ForecastDialog title="Taxes" onForecast={forecastTaxes} onClose={() => setForecastOpen(false)} onSaved={onDataChanged} />}
    </div>
  )
}

function TaxDashboard({ records, year, month }: { records: TaxRecord[]; year: string; month: string }) {
  const totals = new Map<string, number>()
  const monthly = new Map<string, number>()
  let estimates = 0
  for (const record of records) {
    totals.set(record.category, (totals.get(record.category) ?? 0) + record.amountCents)
    const month = record.date.slice(0, 7)
    monthly.set(month, (monthly.get(month) ?? 0) + record.amountCents)
    if (record.is_estimated) estimates += 1
  }
  const categories = [...totals].sort((a, b) => b[1] - a[1])
  const months = [...monthly].sort(([first], [second]) => first.localeCompare(second))
  const total = records.reduce((sum, record) => sum + record.amountCents, 0)

  return (
    <div className="expense-dashboard">
      <div className="expense-metrics">
        <article className="expense-metric-card"><span>Total taxes</span><strong data-sensitive>{formatExactCurrency(total)}</strong><small>For the selected period</small></article>
        <article className="expense-metric-card"><span>Transactions</span><strong>{records.length.toLocaleString()}</strong><small>Saved tax entries</small></article>
        <article className="expense-metric-card"><span>Estimated entries</span><strong>{estimates.toLocaleString()}</strong><small>Forecasts not yet confirmed</small></article>
        <article className="expense-metric-card"><span>Top category</span><strong>{categories[0]?.[0] ?? '—'}</strong><small data-sensitive>{categories[0] ? formatExactCurrency(categories[0][1]) : 'No tax entries yet'}</small></article>
      </div>
      <div className="expense-chart-grid income-chart-grid">
        <section className="expense-chart-card category-chart-card">
          <div className="expense-chart-heading"><div><h2>Taxes by category</h2><p>Saved estimated and actual payments</p></div></div>
          <ul className="tax-category-list">
            {categories.map(([category, amount]) => <li key={category}><span>{category}</span><strong data-sensitive>{formatExactCurrency(amount)}</strong><small data-sensitive>{total ? Math.round(amount / total * 100) : 0}%</small></li>)}
            {categories.length === 0 && <li className="chart-empty">No tax entries in this period.</li>}
          </ul>
        </section>
        <TimeSeriesBarChart
          key={`${year}-${month}`}
          values={months.map(([period, valueCents]) => ({ period, valueCents }))}
          year={year}
          month={month}
          title="Taxes over time"
          description="Tax payment totals"
          emptyMessage="Monthly taxes will appear here."
          positiveColor="#57936a"
          ariaLabel="Tax payment totals over time"
        />
      </div>
    </div>
  )
}
