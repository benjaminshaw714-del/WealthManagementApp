import { useEffect, useState, type FormEvent } from 'react'
import { createTax, getTaxCategories } from '../../api/wealth'
import { formatExactCurrency } from '../../types/finance'
import type { PeriodId, PeriodOption, TaxEntryDraft } from '../../types/finance'
import { EntryDateModeFields, type EntryMode } from '../../components/EntryDateModeFields'
import { spreadMonthCount } from '../../components/monthRange'

const CUSTOM_CATEGORY = '__custom__'

function localDateValue() {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

function selectedYear(period: PeriodId, options: PeriodOption[]) {
  if (period === 'ytd') {
    return options.find((option) => option.kind === 'year_to_date')?.label.match(/\d{4}/)?.[0]
      ?? String(new Date().getFullYear())
  }
  if (/^\d{4}/.test(period)) return period.slice(0, 4)
  return String(new Date().getFullYear())
}

function amountToCents(value: string) {
  if (!/^\d+(?:\.\d{1,2})?$/.test(value)) return null
  const [whole, fraction = ''] = value.split('.')
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
  return Number.isSafeInteger(cents) && cents > 0 ? cents : null
}

export function TaxEntryDialog({
  period,
  periodOptions,
  onClose,
  onSaved,
}: {
  period: PeriodId
  periodOptions: PeriodOption[]
  onClose: () => void
  onSaved: () => void
}) {
  const year = selectedYear(period, periodOptions)
  const [mode, setMode] = useState<EntryMode>('single')
  const [date, setDate] = useState(localDateValue)
  const [startMonth, setStartMonth] = useState(`${year}-01`)
  const [endMonth, setEndMonth] = useState(`${year}-12`)
  const [categories, setCategories] = useState<string[]>([])
  const [categorySelection, setCategorySelection] = useState('')
  const [customCategory, setCustomCategory] = useState('')
  const [description, setDescription] = useState('')
  const [amount, setAmount] = useState('')
  const [isEstimated, setIsEstimated] = useState(false)
  const [replaceEstimated, setReplaceEstimated] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [loadingCategories, setLoadingCategories] = useState(true)
  const amountCents = amountToCents(amount)
  const monthCount = spreadMonthCount(startMonth, endMonth)
  const invalidSpread = mode === 'spread' && (!monthCount || !amountCents || amountCents < monthCount)
  const category = categorySelection === CUSTOM_CATEGORY ? customCategory.trim() : categorySelection

  useEffect(() => {
    const controller = new AbortController()
    getTaxCategories(controller.signal)
      .then(setCategories)
      .catch((loadError: unknown) => {
        if (!controller.signal.aborted) {
          setError(loadError instanceof Error ? loadError.message : 'Could not load tax categories.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingCategories(false)
      })
    return () => controller.abort()
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!category || !amountCents || invalidSpread) return
    const shared = {
      category,
      description: description.trim() || null,
      amountCents,
      is_estimated: isEstimated,
      replace_estimated: replaceEstimated,
    }
    const payload: TaxEntryDraft = mode === 'single'
      ? { ...shared, date }
      : { ...shared, start_month: startMonth, end_month: endMonth }
    setSaving(true)
    setError('')
    setMessage('')
    try {
      const saved = await createTax(payload)
      const count = saved.records.length
      const entryMessage = mode === 'single'
        ? `${formatExactCurrency(saved.records[0].amountCents)} tax entry saved.`
        : `${count} monthly tax entries saved.`
      setMessage(saved.replaced_count
        ? `${entryMessage} Replaced ${saved.replaced_count} estimated ${saved.replaced_count === 1 ? 'entry' : 'entries'}.`
        : entryMessage)
      onSaved()
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Could not save tax entry.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section className="expense-dialog income-dialog" role="dialog" aria-modal="true" aria-labelledby="tax-dialog-title">
        <header className="expense-dialog-header">
          <div><p className="expense-dialog-eyebrow">TAX TRACKER</p><h2 id="tax-dialog-title">Add tax entry</h2></div>
          <button className="dialog-close" type="button" onClick={onClose} aria-label="Close tax form">×</button>
        </header>
        <form className="expense-form" onSubmit={(event) => void submit(event)}>
          <EntryDateModeFields
            mode={mode}
            onModeChange={setMode}
            date={date}
            onDateChange={setDate}
            startMonth={startMonth}
            endMonth={endMonth}
            onStartMonthChange={setStartMonth}
            onEndMonthChange={setEndMonth}
            amountCents={amountCents}
          />
          <label className="expense-field">
            <span>Category</span>
            <select value={categorySelection} onChange={(event) => setCategorySelection(event.target.value)} disabled={loadingCategories} required>
              <option value="">{loadingCategories ? 'Loading categories…' : 'Choose a category'}</option>
              {categories.map((item) => <option value={item} key={item}>{item}</option>)}
              <option value={CUSTOM_CATEGORY}>Type a new category…</option>
            </select>
            {categorySelection === CUSTOM_CATEGORY && (
              <input aria-label="New tax category" placeholder="New category name" value={customCategory} onChange={(event) => setCustomCategory(event.target.value)} maxLength={100} required />
            )}
          </label>
          <label className="expense-field"><span>Description <small>(optional)</small></span><textarea value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Add a note" maxLength={1000} rows={2} /></label>
          <label className="expense-field">
            <span>Amount ($) {mode === 'spread' && '· total for period'}</span>
            <span className="amount-input-wrap"><span aria-hidden="true">$</span><input data-sensitive type="number" inputMode="decimal" min="0.01" step="0.01" value={amount} onChange={(event) => setAmount(event.target.value)} placeholder="0.00" required /></span>
          </label>
          <label className="estimate-option"><input type="checkbox" checked={isEstimated} onChange={(event) => { setIsEstimated(event.target.checked); setReplaceEstimated(!event.target.checked) }} /><span>Mark as estimated</span></label>
          <label className="estimate-option"><input type="checkbox" checked={replaceEstimated} onChange={(event) => setReplaceEstimated(event.target.checked)} /><span>Replace existing estimated entries for this category and period</span></label>
          {error && <p className="form-message form-error" role="alert">{error}</p>}
          {message && <p className="form-message form-success" role="status" data-sensitive>{message}</p>}
          <footer className="expense-form-actions">
            <button className="cancel-button" type="button" onClick={onClose} disabled={saving}>Cancel</button>
            <button className="save-expense-button" type="submit" disabled={saving || loadingCategories || !category || !amountCents || invalidSpread}>{saving ? 'Saving…' : 'Save tax entry'}</button>
          </footer>
        </form>
      </section>
    </div>
  )
}
