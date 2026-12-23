import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  getExpenseCategories,
  getExpenses,
  updateExpense,
  updateExpenseCategory,
  updateExpenseSubcategory,
} from '../../api/wealth'
import { PeriodSelector } from '../../components/PeriodSelector'
import { TimeSeriesBarChart } from '../../components/TimeSeriesBarChart'
import { usePrivacyMode } from '../../context/usePrivacyMode'
import {
  formatExactCurrency,
} from '../../types/finance'
import type {
  ExpenseCategory,
  ExpenseDraft,
  ExpenseRecord,
  PeriodId,
  PeriodOption,
} from '../../types/finance'
import { ExpenseEntryDialog } from './ExpenseEntryDialog'

type ExpenseState =
  | { status: 'loading' }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; expenses: ExpenseRecord[]; categories: ExpenseCategory[]; requestKey: string }

type SortKey = 'date' | 'broadCategory' | 'subcategory' | 'description' | 'amountCents'
type TableSection = 'transactions' | 'categories'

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

export function ExpenseTracker({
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
  const [tableSection, setTableSection] = useState<TableSection>('transactions')
  const [state, setState] = useState<ExpenseState>({ status: 'loading' })
  const [dialogOpen, setDialogOpen] = useState(false)
  const [sortKey, setSortKey] = useState<SortKey>('date')
  const [sortAscending, setSortAscending] = useState(false)
  const [editId, setEditId] = useState<number | null>(null)
  const [draft, setDraft] = useState<ExpenseDraft | null>(null)
  const [editAmount, setEditAmount] = useState('')
  const [savingId, setSavingId] = useState<number | null>(null)
  const [editError, setEditError] = useState('')
  const [taxonomyEdit, setTaxonomyEdit] = useState<{ key: string; name: string } | null>(null)
  const [taxonomySaving, setTaxonomySaving] = useState(false)
  const [taxonomyError, setTaxonomyError] = useState('')
  const requestKey = `${year}:${month}:${reloadKey}`

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      getExpenses(year, month, controller.signal),
      getExpenseCategories(controller.signal),
    ])
      .then(([expenses, categories]) => {
        if (!controller.signal.aborted) setState({ status: 'ready', expenses, categories, requestKey })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load expenses.',
            requestKey,
          })
        }
      })
    return () => controller.abort()
  }, [month, reloadKey, requestKey, year])

  const sortedExpenses = useMemo(() => {
    if (state.status !== 'ready') return []
    return [...state.expenses].sort((a, b) => {
      const first = a[sortKey]
      const second = b[sortKey]
      const comparison = typeof first === 'number' && typeof second === 'number'
        ? first - second
        : String(first).localeCompare(String(second), undefined, { numeric: true, sensitivity: 'base' })
      return (sortAscending ? comparison : -comparison) || b.id - a.id
    })
  }, [sortAscending, sortKey, state])

  function beginEdit(expense: ExpenseRecord) {
    setEditId(expense.id)
    setDraft({
      date: expense.date,
      subcategoryId: state.status === 'ready'
        ? state.categories.flatMap((category) => category.subcategories)
          .find((subcategory) => subcategory.name === expense.subcategory
            && state.categories.find((category) => category.name === expense.broadCategory)?.subcategories
              .some((item) => item.id === subcategory.id))?.id ?? 0
        : 0,
      description: expense.description,
      amountCents: expense.amountCents,
    })
    setEditAmount((expense.amountCents / 100).toFixed(2))
    setEditError('')
  }

  async function saveExpense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (editId === null || !draft) return
    const amountCents = amountToCents(editAmount)
    if (!amountCents || !draft.subcategoryId || !draft.description.trim()) {
      setEditError('Enter a valid amount, category, and description.')
      return
    }
    setSavingId(editId)
    setEditError('')
    try {
      await updateExpense(editId, { ...draft, description: draft.description.trim(), amountCents })
      setEditId(null)
      setDraft(null)
      onDataChanged()
    } catch (error) {
      setEditError(error instanceof Error ? error.message : 'Could not save this expense.')
    } finally {
      setSavingId(null)
    }
  }

  async function saveTaxonomy(event: FormEvent<HTMLFormElement>, kind: 'category' | 'subcategory', id: number, categoryId?: number) {
    event.preventDefault()
    if (!taxonomyEdit || !taxonomyEdit.name.trim()) return
    setTaxonomySaving(true)
    setTaxonomyError('')
    try {
      if (kind === 'category') {
        const updated = await updateExpenseCategory(id, taxonomyEdit.name.trim())
        setState((current) => current.status === 'ready'
          ? {
            ...current,
            categories: current.categories.map((category) => category.id === id ? updated : category),
            expenses: current.expenses.map((expense) => expense.broadCategory === current.categories.find((category) => category.id === id)?.name
              ? { ...expense, broadCategory: updated.name }
              : expense),
          }
          : current)
      } else {
        const updated = await updateExpenseSubcategory(id, taxonomyEdit.name.trim())
        setState((current) => current.status === 'ready'
          ? {
            ...current,
            categories: current.categories.map((category) => category.id === categoryId
              ? { ...category, subcategories: category.subcategories.map((subcategory) => subcategory.id === id ? updated : subcategory) }
              : category),
            expenses: current.expenses.map((expense) => {
              const parent = current.categories.find((category) => category.id === categoryId)
              return parent?.name === expense.broadCategory && expense.subcategory === current.categories
                .flatMap((category) => category.subcategories)
                .find((subcategory) => subcategory.id === id)?.name
                ? { ...expense, subcategory: updated.name }
                : expense
            }),
          }
          : current)
      }
      setTaxonomyEdit(null)
    } catch (error) {
      setTaxonomyError(error instanceof Error ? error.message : 'Could not update this category.')
    } finally {
      setTaxonomySaving(false)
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
    <div className="dashboard expense-tracker">
      <header className="module-heading">
        <div>
          <p className="module-eyebrow">YOUR FINANCES</p>
          <h1>Expenses</h1>
          <p className="module-description">Explore, review, and manage your spending.</p>
        </div>
      </header>

      <section className="flow-card expense-module-card">
        <div className="expense-toolbar">
          <div className="expense-toolbar-actions">
            <button className="add-expense-button" type="button" onClick={() => setDialogOpen(true)}>
              <span aria-hidden="true">+</span> Add expenses
            </button>
            <PeriodSelector
              year={year}
              month={month}
              options={periodOptions}
              onYearChange={onYearChange}
              onMonthChange={onMonthChange}
            />
          </div>
          <div className="view-switch" role="group" aria-label="Expense view">
            <button type="button" className={view === 'table' ? 'selected' : ''} onClick={() => setView('table')} aria-pressed={view === 'table'}>
              <span aria-hidden="true">▦</span> Table
            </button>
            <button type="button" className={view === 'dashboard' ? 'selected' : ''} onClick={() => setView('dashboard')} aria-pressed={view === 'dashboard'}>
              <span aria-hidden="true">◔</span> Dashboard
            </button>
          </div>
        </div>

        {loading && <p className="dashboard-message" role="status">Loading expense data…</p>}
        {state.status === 'error' && state.requestKey === requestKey && (
          <div className="dashboard-error" role="alert">
            <p>Could not load expenses: {state.message}</p>
            <button type="button" onClick={onDataChanged}>Try again</button>
          </div>
        )}
        {ready && view === 'dashboard' && (
          <ExpenseDashboard expenses={state.expenses} year={year} month={month} />
        )}
        {ready && view === 'table' && (
          <div className="expense-table-content">
            <div className="table-section-tabs" role="tablist" aria-label="Expense data">
              <button type="button" role="tab" aria-selected={tableSection === 'transactions'} className={tableSection === 'transactions' ? 'selected' : ''} onClick={() => setTableSection('transactions')}>
                Transactions <span>{state.expenses.length}</span>
              </button>
              <button type="button" role="tab" aria-selected={tableSection === 'categories'} className={tableSection === 'categories' ? 'selected' : ''} onClick={() => setTableSection('categories')}>
                Categories <span>{state.categories.length}</span>
              </button>
            </div>
            {tableSection === 'transactions' && (
              <>
                <div className="table-summary">
                  <span>{state.expenses.length.toLocaleString()} transactions in this period</span>
                  <span>Amounts in USD · Select a row to edit</span>
                </div>
                {editError && <p className="table-error" role="alert">{editError}</p>}
                <div className="expense-table-scroll">
                  <table className="expense-table">
                    <thead>
                      <tr>
                        {([
                          ['date', 'Date'],
                          ['broadCategory', 'Category'],
                          ['subcategory', 'Subcategory'],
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
                      {sortedExpenses.map((expense) => (
                        <tr key={expense.id}>
                          {editId === expense.id && draft && (
                            <td colSpan={6}>
                              <form className="expense-row-edit" onSubmit={(event) => void saveExpense(event)}>
                                <label><span>Date</span><input type="date" value={draft.date} onChange={(event) => setDraft({ ...draft, date: event.target.value })} required /></label>
                                <label><span>Category</span>
                                  <select
                                    value={draft.subcategoryId || ''}
                                    onChange={(event) => setDraft({ ...draft, subcategoryId: Number(event.target.value) })}
                                    required
                                  >
                                    <option value="" disabled>Choose subcategory</option>
                                    {state.categories.map((category) => (
                                      <optgroup label={category.name} key={category.id}>
                                        {category.subcategories.map((subcategory) => (
                                          <option value={subcategory.id} key={subcategory.id}>{subcategory.name}</option>
                                        ))}
                                      </optgroup>
                                    ))}
                                  </select>
                                </label>
                                <label><span>Description</span><input value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} maxLength={1000} required /></label>
                                <label><span>Amount ($)</span><input data-sensitive inputMode="decimal" value={editAmount} onChange={(event) => setEditAmount(event.target.value)} required /></label>
                                <div className="row-edit-actions">
                                  <button className="small-primary-button" type="submit" disabled={savingId === expense.id}>{savingId === expense.id ? 'Saving…' : 'Save'}</button>
                                  <button className="small-secondary-button" type="button" onClick={() => { setEditId(null); setDraft(null); setEditError('') }}>Cancel</button>
                                </div>
                              </form>
                            </td>
                          )}
                          {editId !== expense.id && (
                            <>
                              <td>{dateLabel(expense.date)}</td>
                              <td><span className="category-chip">{expense.broadCategory}</span></td>
                              <td>{expense.subcategory}</td>
                              <td className="description-cell">{expense.description}</td>
                              <td className="amount-column">{formatExactCurrency(expense.amountCents)}</td>
                              <td className="row-action-cell"><button type="button" className="text-action" onClick={() => beginEdit(expense)}>Edit</button></td>
                            </>
                          )}
                        </tr>
                      ))}
                      {sortedExpenses.length === 0 && <tr><td className="empty-table" colSpan={6}>No expenses found for this period. Add an expense to get started.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {tableSection === 'categories' && (
              <section className="taxonomy-section">
                <div className="table-summary">
                  <span>Broad categories and subcategories</span>
                  <span>Rename items to update existing transactions.</span>
                </div>
                {taxonomyError && <p className="table-error" role="alert">{taxonomyError}</p>}
                <div className="taxonomy-list">
                  {state.categories.map((category) => (
                    <article className="taxonomy-card" key={category.id}>
                      <header>
                        {taxonomyEdit?.key === `category-${category.id}` ? (
                          <form className="taxonomy-edit-form" onSubmit={(event) => void saveTaxonomy(event, 'category', category.id)}>
                            <input aria-label="Broad category name" value={taxonomyEdit.name} onChange={(event) => setTaxonomyEdit({ ...taxonomyEdit, name: event.target.value })} maxLength={80} required />
                            <button className="small-primary-button" type="submit" disabled={taxonomySaving}>{taxonomySaving ? 'Saving…' : 'Save'}</button>
                            <button className="small-secondary-button" type="button" onClick={() => setTaxonomyEdit(null)}>Cancel</button>
                          </form>
                        ) : (
                          <>
                            <h3>{category.name}</h3>
                            <button className="text-action" type="button" onClick={() => { setTaxonomyEdit({ key: `category-${category.id}`, name: category.name }); setTaxonomyError('') }}>Edit name</button>
                          </>
                        )}
                      </header>
                      <ul>
                        {category.subcategories.map((subcategory) => (
                          <li key={subcategory.id}>
                            {taxonomyEdit?.key === `subcategory-${subcategory.id}` ? (
                              <form className="taxonomy-edit-form" onSubmit={(event) => void saveTaxonomy(event, 'subcategory', subcategory.id, category.id)}>
                                <input aria-label={`${category.name} subcategory name`} value={taxonomyEdit.name} onChange={(event) => setTaxonomyEdit({ ...taxonomyEdit, name: event.target.value })} maxLength={80} required />
                                <button className="small-primary-button" type="submit" disabled={taxonomySaving}>{taxonomySaving ? 'Saving…' : 'Save'}</button>
                                <button className="small-secondary-button" type="button" onClick={() => setTaxonomyEdit(null)}>Cancel</button>
                              </form>
                            ) : (
                              <>
                                <span>{subcategory.name}</span>
                                <button className="text-action" type="button" onClick={() => { setTaxonomyEdit({ key: `subcategory-${subcategory.id}`, name: subcategory.name }); setTaxonomyError('') }}>Edit</button>
                              </>
                            )}
                          </li>
                        ))}
                        {category.subcategories.length === 0 && <li className="taxonomy-empty">No subcategories yet.</li>}
                      </ul>
                    </article>
                  ))}
                </div>
              </section>
            )}
          </div>
        )}
        <footer className="flow-card-footer">
          <span className="data-note"><span className="info-mark">i</span> Expense data from your SQLite database.</span>
        </footer>
      </section>
      {dialogOpen && (
        <ExpenseEntryDialog
          period={period}
          periodOptions={periodOptions}
          onClose={() => setDialogOpen(false)}
          onSaved={onDataChanged}
        />
      )}
    </div>
  )
}

function ExpenseDashboard({ expenses, year, month }: { expenses: ExpenseRecord[]; year: string; month: string }) {
  const { privacyMode } = usePrivacyMode()
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null)
  const total = expenses.reduce((sum, expense) => sum + expense.amountCents, 0)
  const categoryTotals = useMemo(() => {
    const totals = new Map<string, number>()
    for (const expense of expenses) totals.set(expense.broadCategory, (totals.get(expense.broadCategory) ?? 0) + expense.amountCents)
    return [...totals].map(([category, amountCents]) => ({ category, amountCents }))
      .sort((a, b) => b.amountCents - a.amountCents)
  }, [expenses])
  const subcategoryTotals = useMemo(() => {
    const totals = new Map<string, number>()
    for (const expense of expenses) {
      const key = `${expense.broadCategory} · ${expense.subcategory}`
      totals.set(key, (totals.get(key) ?? 0) + expense.amountCents)
    }
    return [...totals].map(([name, amountCents]) => ({ name, amountCents }))
      .sort((a, b) => b.amountCents - a.amountCents)
      .slice(0, 7)
  }, [expenses])
  const monthlyTotals = useMemo(() => {
    const totals = new Map<string, number>()
    for (const expense of expenses) {
      const month = expense.date.slice(0, 7)
      totals.set(month, (totals.get(month) ?? 0) + expense.amountCents)
    }
    return [...totals].sort(([a], [b]) => a.localeCompare(b))
  }, [expenses])
  const gradient = useMemo(() => {
    if (total === 0) return '#e8ede8 0% 100%'
    let cursor = 0
    return categoryTotals.map((item, index) => {
      const start = cursor
      cursor += item.amountCents / total * 100
      return `${chartColors[index % chartColors.length]} ${start}% ${cursor}%`
    }).join(', ')
  }, [categoryTotals, total])
  const maxSubcategory = subcategoryTotals[0]?.amountCents ?? 0
  const average = expenses.length ? Math.round(total / expenses.length) : 0
  const highestCategory = categoryTotals[0]
  const selectedSubcategories = selectedCategory === null
    ? []
    : [...expenses.reduce((totals, expense) => {
      if (expense.broadCategory === selectedCategory) {
        totals.set(expense.subcategory, (totals.get(expense.subcategory) ?? 0) + expense.amountCents)
      }
      return totals
    }, new Map<string, number>())]
      .map(([name, amountCents]) => ({ name, amountCents }))
      .sort((first, second) => second.amountCents - first.amountCents)
  const selectedTotal = selectedSubcategories.reduce((sum, item) => sum + item.amountCents, 0)

  return (
    <div className="expense-dashboard">
      <div className="expense-metrics">
        <article className="expense-metric-card">
          <span>Total expenses</span><strong data-sensitive>{formatExactCurrency(total)}</strong><small>For the selected period</small>
        </article>
        <article className="expense-metric-card">
          <span>Transactions</span><strong>{expenses.length.toLocaleString()}</strong><small>Recorded expenses</small>
        </article>
        <article className="expense-metric-card">
          <span>Average transaction</span><strong data-sensitive>{formatExactCurrency(average)}</strong><small>Across this period</small>
        </article>
        <article className="expense-metric-card">
          <span>Top category</span><strong>{highestCategory?.category ?? '—'}</strong><small data-sensitive>{highestCategory ? formatExactCurrency(highestCategory.amountCents) : 'No expenses yet'}</small>
        </article>
      </div>

      <div className="expense-chart-grid">
        <section className="expense-chart-card category-chart-card">
          <div className="expense-chart-heading"><div><h2>Spending by category</h2><p>Share of total expenses</p></div></div>
          <div className="category-chart-content">
            <div className="expense-donut" role="img" aria-label={privacyMode ? 'Expenses by broad category; values hidden' : `Expenses by broad category, total ${formatExactCurrency(total)}`} style={{ background: `conic-gradient(${gradient})` }}>
              <div><span>Total spent</span><strong data-sensitive>{formatExactCurrency(total)}</strong></div>
            </div>
            <ul className="category-legend expense-category-legend">
              {categoryTotals.map((item, index) => (
                <li key={item.category}>
                  <button
                    className="category-legend-row"
                    type="button"
                    onClick={() => setSelectedCategory(item.category)}
                    aria-label={`Show ${item.category} subcategory breakdown`}
                  >
                    <span className="legend-dot" style={{ backgroundColor: chartColors[index % chartColors.length] }} />
                    <span className="legend-name">{item.category}</span>
                    <strong data-sensitive>{formatExactCurrency(item.amountCents)}</strong>
                    <small data-sensitive>{total ? Math.round(item.amountCents / total * 100) : 0}%</small>
                  </button>
                </li>
              ))}
              {categoryTotals.length === 0 && <li className="chart-empty">No category spending in this period.</li>}
            </ul>
          </div>
        </section>

        <section className="expense-chart-card subcategory-chart-card">
          <div className="expense-chart-heading"><div><h2>Largest subcategories</h2><p>Top spending areas</p></div></div>
          <div className="subcategory-bars">
            {subcategoryTotals.map((item, index) => (
              <div className="subcategory-bar-row" key={item.name}>
                <div className="subcategory-bar-label"><span>{item.name}</span>                <strong data-sensitive>{formatExactCurrency(item.amountCents)}</strong></div>
                <div className="subcategory-bar-track"><span style={{ width: `${maxSubcategory ? item.amountCents / maxSubcategory * 100 : 0}%`, backgroundColor: chartColors[index % chartColors.length] }} /></div>
              </div>
            ))}
            {subcategoryTotals.length === 0 && <p className="chart-empty">Subcategory spending will appear here.</p>}
          </div>
        </section>

        <TimeSeriesBarChart
          key={`${year}-${month}`}
          values={monthlyTotals.map(([period, valueCents]) => ({ period, valueCents }))}
          year={year}
          month={month}
          title="Spending over time"
          description="Expense totals"
          emptyMessage="Monthly spending will appear here."
          ariaLabel="Expense totals over time"
        />
      </div>
      {selectedCategory !== null && (
        <div
          className="dialog-backdrop"
          onClick={(event) => {
            if (event.target === event.currentTarget) setSelectedCategory(null)
          }}
        >
          <section
            className="expense-dialog category-breakdown-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="category-breakdown-title"
          >
            <header className="expense-dialog-header">
              <div>
                <p className="expense-dialog-eyebrow">SPENDING BY CATEGORY</p>
                <h2 id="category-breakdown-title">{selectedCategory}</h2>
                <p className="category-breakdown-total"><span data-sensitive>{formatExactCurrency(selectedTotal)}</span> total</p>
              </div>
              <button
                className="dialog-close"
                type="button"
                aria-label="Close subcategory breakdown"
                onClick={() => setSelectedCategory(null)}
              >
                ×
              </button>
            </header>
            <ul className="category-breakdown-list">
              {selectedSubcategories.map((item) => (
                <li key={item.name}>
                  <span>{item.name}</span>
                  <strong data-sensitive>{formatExactCurrency(item.amountCents)}</strong>
                  <small data-sensitive>{selectedTotal ? (item.amountCents / selectedTotal * 100).toLocaleString('en-US', { maximumFractionDigits: 1 }) : '0'}%</small>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </div>
  )
}
