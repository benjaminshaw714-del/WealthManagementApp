import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { createIncome, getIncomeCategories } from '../../api/wealth'
import { formatExactCurrency } from '../../types/finance'
import type { IncomeEntryDraft, PeriodId, PeriodOption } from '../../types/finance'
import { EntryDateModeFields, type EntryMode } from '../../components/EntryDateModeFields'
import { spreadMonthCount } from '../../components/monthRange'

const CUSTOM_CATEGORY = '__custom__'

function localDateValue() {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

function amountToCents(value: string) {
  if (!/^\d+(?:\.\d{1,2})?$/.test(value)) return null
  const [whole, fraction = ''] = value.split('.')
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
  return Number.isSafeInteger(cents) && cents > 0 ? cents : null
}

function selectedYear(period: PeriodId, options: PeriodOption[]) {
  if (period === 'ytd') {
    return options.find((option) => option.kind === 'year_to_date')?.label.match(/\d{4}/)?.[0]
      ?? String(new Date().getFullYear())
  }
  if (/^\d{4}/.test(period)) return period.slice(0, 4)
  return String(new Date().getFullYear())
}

export function IncomeEntryDialog({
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
  const [categories, setCategories] = useState<string[]>([])
  const [categorySelection, setCategorySelection] = useState('')
  const [customCategory, setCustomCategory] = useState('')
  const [description, setDescription] = useState('')
  const [amount, setAmount] = useState('')
  const [isEstimated, setIsEstimated] = useState(false)
  const [replaceEstimated, setReplaceEstimated] = useState(true)
  const [mode, setMode] = useState<EntryMode>('single')
  const [date, setDate] = useState(localDateValue)
  const year = selectedYear(period, periodOptions)
  const [startMonth, setStartMonth] = useState(`${year}-01`)
  const [endMonth, setEndMonth] = useState(`${year}-12`)
  const [loadingCategories, setLoadingCategories] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [savedMessage, setSavedMessage] = useState('')
  const dialogRef = useRef<HTMLElement>(null)
  const amountCents = useMemo(() => amountToCents(amount), [amount])
  const spreadMonths = spreadMonthCount(startMonth, endMonth)

  useEffect(() => {
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialogRef.current?.focus()

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose()
        return
      }
      if (event.key !== 'Tab' || !dialogRef.current) return
      const focusable = dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)',
      )
      const first = focusable.item(0)
      const last = focusable.item(focusable.length - 1)
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last?.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first?.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    const controller = new AbortController()
    getIncomeCategories(controller.signal)
      .then(setCategories)
      .catch((loadError: unknown) => {
        if (!controller.signal.aborted) {
          setError(loadError instanceof Error ? loadError.message : 'Could not load income categories.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingCategories(false)
      })

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      controller.abort()
      previousFocus?.focus()
    }
  }, [onClose])

  const category = categorySelection === CUSTOM_CATEGORY ? customCategory.trim() : categorySelection
  const invalidSpread = mode === 'spread' && (!spreadMonths || !amountCents || amountCents < spreadMonths)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!category || !amountCents || invalidSpread) return
    const payload: IncomeEntryDraft = mode === 'single'
      ? {
        date,
        category,
        description: description.trim() || null,
        amountCents,
        is_estimated: isEstimated,
        replace_estimated: replaceEstimated,
      }
      : {
        start_month: startMonth,
        end_month: endMonth,
        category,
        description: description.trim() || null,
        amountCents,
        is_estimated: isEstimated,
        replace_estimated: replaceEstimated,
      }
    setSaving(true)
    setError('')
    setSavedMessage('')
    try {
      const saved = await createIncome(payload)
      const count = saved.records.length
      const entryMessage = mode === 'single'
        ? `${formatExactCurrency(saved.records[0].amountCents)} income saved.`
        : `${count} monthly income entries saved.`
      setSavedMessage(saved.replaced_count
        ? `${entryMessage} Replaced ${saved.replaced_count} estimated ${saved.replaced_count === 1 ? 'entry' : 'entries'}.`
        : entryMessage)
      setDescription('')
      setAmount('')
      onSaved()
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Could not save income.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section
        className="expense-dialog income-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="income-dialog-title"
        ref={dialogRef}
        tabIndex={-1}
      >
        <header className="expense-dialog-header">
          <div>
            <p className="expense-dialog-eyebrow">INCOME TRACKER</p>
            <h2 id="income-dialog-title">Add income</h2>
          </div>
          <button className="dialog-close" type="button" onClick={onClose} aria-label="Close income form">×</button>
        </header>

        <form className="expense-form" onSubmit={(event) => void handleSubmit(event)}>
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
            <select
              value={categorySelection}
              onChange={(event) => setCategorySelection(event.target.value)}
              required={categorySelection !== CUSTOM_CATEGORY}
              disabled={loadingCategories}
            >
              <option value="">{loadingCategories ? 'Loading categories…' : 'Choose a category'}</option>
              {categories.map((item) => <option value={item} key={item}>{item}</option>)}
              <option value={CUSTOM_CATEGORY}>Type a new category…</option>
            </select>
            {categorySelection === CUSTOM_CATEGORY && (
              <input
                aria-label="New income category"
                placeholder="New category name"
                value={customCategory}
                onChange={(event) => setCustomCategory(event.target.value)}
                maxLength={100}
                required
              />
            )}
          </label>

          <label className="estimate-option">
            <input
              type="checkbox"
              checked={isEstimated}
              onChange={(event) => {
                setIsEstimated(event.target.checked)
                setReplaceEstimated(!event.target.checked)
              }}
            />
            <span>Mark as estimated</span>
          </label>
          <label className="estimate-option">
            <input type="checkbox" checked={replaceEstimated} onChange={(event) => setReplaceEstimated(event.target.checked)} />
            <span>Replace existing estimated entries for this category and period</span>
          </label>

          <label className="expense-field">
            <span>Description <small>(optional)</small></span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Add a note" maxLength={1000} rows={2} />
          </label>

          <label className="expense-field">
            <span>Amount ($) {mode === 'spread' && '· total for period'}</span>
            <span className="amount-input-wrap">
              <span aria-hidden="true">$</span>
              <input
                data-sensitive
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                placeholder="0.00"
                required
              />
            </span>
            {amount && amountCents === null && <span className="field-hint">Enter a positive amount with up to two decimal places.</span>}
          </label>

          {error && <p className="form-message form-error" role="alert">{error}</p>}
          {savedMessage && <p className="form-message form-success" role="status" data-sensitive>{savedMessage}</p>}

          <footer className="expense-form-actions">
            <button className="cancel-button" type="button" onClick={onClose} disabled={saving}>Cancel</button>
            <button className="save-expense-button" type="submit" disabled={saving || loadingCategories || !category || !amountCents || invalidSpread}>
              {saving ? 'Saving…' : 'Save income'}
            </button>
          </footer>
        </form>
      </section>
    </div>
  )
}
