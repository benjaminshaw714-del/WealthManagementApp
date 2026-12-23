import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import {
  createExpense,
  createExpenseCategory,
  createExpenseSubcategory,
  getExpenseCategories,
  uploadExpenseCsv,
} from '../../api/wealth'
import { formatCurrency } from '../../types/finance'
import type { ExpenseCategory, PeriodId, PeriodOption } from '../../types/finance'
import { EntryDateModeFields, type EntryMode } from '../../components/EntryDateModeFields'
import { spreadMonthCount } from '../../components/monthRange'
import type { ExpenseEntryDraft } from '../../types/finance'

function localDateValue() {
  const now = new Date()
  const localDate = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
  return localDate.toISOString().slice(0, 10)
}

function dollarsToCents(value: string) {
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

export function ExpenseEntryDialog({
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
  const [categories, setCategories] = useState<ExpenseCategory[]>([])
  const [categoryId, setCategoryId] = useState('')
  const [subcategoryId, setSubcategoryId] = useState('')
  const [mode, setMode] = useState<EntryMode>('single')
  const [date, setDate] = useState(localDateValue)
  const year = selectedYear(period, periodOptions)
  const [startMonth, setStartMonth] = useState(`${year}-01`)
  const [endMonth, setEndMonth] = useState(`${year}-12`)
  const [description, setDescription] = useState('')
  const [amount, setAmount] = useState('')
  const [newCategory, setNewCategory] = useState('')
  const [newSubcategory, setNewSubcategory] = useState('')
  const [addingCategory, setAddingCategory] = useState(false)
  const [addingSubcategory, setAddingSubcategory] = useState(false)
  const [loadingCategories, setLoadingCategories] = useState(true)
  const [saving, setSaving] = useState(false)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')
  const [savedMessage, setSavedMessage] = useState('')
  const dialogRef = useRef<HTMLElement>(null)
  const csvInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialogRef.current?.focus()

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose()
        return
      }

      if (event.key !== 'Tab' || !dialogRef.current) return
      const focusableElements = dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)',
      )
      const firstElement = focusableElements.item(0)
      const lastElement = focusableElements.item(focusableElements.length - 1)

      if (event.shiftKey && document.activeElement === firstElement) {
        event.preventDefault()
        lastElement?.focus()
      } else if (!event.shiftKey && document.activeElement === lastElement) {
        event.preventDefault()
        firstElement?.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    const controller = new AbortController()
    getExpenseCategories(controller.signal)
      .then(setCategories)
      .catch((loadError: unknown) => {
        if (!controller.signal.aborted) {
          setError(loadError instanceof Error ? loadError.message : 'Could not load expense categories.')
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

  const selectedCategory = categories.find((category) => String(category.id) === categoryId)
  const subcategories = selectedCategory?.subcategories ?? []
  const amountCents = useMemo(() => dollarsToCents(amount), [amount])
  const monthCount = spreadMonthCount(startMonth, endMonth)
  const invalidSpread = mode === 'spread' && (!monthCount || !amountCents || amountCents < monthCount)

  async function handleAddCategory() {
    if (!newCategory.trim()) return
    setError('')
    try {
      const category = await createExpenseCategory(newCategory)
      setCategories((current) => [...current, category].sort((a, b) => a.name.localeCompare(b.name)))
      setCategoryId(String(category.id))
      setSubcategoryId('')
      setNewCategory('')
      setAddingCategory(false)
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : 'Could not add broad category.')
    }
  }

  async function handleAddSubcategory() {
    if (!selectedCategory || !newSubcategory.trim()) return
    setError('')
    try {
      const subcategory = await createExpenseSubcategory(selectedCategory.id, newSubcategory)
      setCategories((current) => current.map((category) =>
        category.id === selectedCategory.id
          ? { ...category, subcategories: [...category.subcategories, subcategory].sort((a, b) => a.name.localeCompare(b.name)) }
          : category,
      ))
      setSubcategoryId(String(subcategory.id))
      setNewSubcategory('')
      setAddingSubcategory(false)
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : 'Could not add subcategory.')
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!amountCents || !subcategoryId || invalidSpread || !selectedCategory) return
    setSaving(true)
    setError('')
    setSavedMessage('')
    try {
      const base = {
        subcategoryId: Number(subcategoryId),
        broad_category_id: selectedCategory.id,
        description: description.trim(),
        amountCents,
      }
      const payload: ExpenseEntryDraft = mode === 'single'
        ? { ...base, date }
        : { ...base, start_month: startMonth, end_month: endMonth }
      const saved = await createExpense(payload)
      setSavedMessage(Array.isArray(saved)
        ? `${saved.length} monthly expense entries saved.`
        : `${formatCurrency(saved.amountCents)} expense saved.`)
      setDescription('')
      setAmount('')
      onSaved()
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Could not save expense.')
    } finally {
      setSaving(false)
    }
  }

  async function handleCsvSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return

    setImporting(true)
    setError('')
    setSavedMessage('')
    try {
      const result = await uploadExpenseCsv(file)
      setSavedMessage(
        `Imported ${result.rowsImported} expenses. Added ${result.categoriesCreated} categories and ${result.subcategoriesCreated} subcategories.`,
      )
      onSaved()
      void getExpenseCategories(new AbortController().signal)
        .then(setCategories)
        .catch((refreshError: unknown) => {
          setError(
            refreshError instanceof Error
              ? `Import succeeded, but categories could not be refreshed: ${refreshError.message}`
              : 'Import succeeded, but categories could not be refreshed.',
          )
        })
    } catch (importError) {
      setError(importError instanceof Error ? importError.message : 'Could not import CSV.')
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section
        className="expense-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="expense-dialog-title"
        ref={dialogRef}
        tabIndex={-1}
      >
        <header className="expense-dialog-header">
          <div>
            <p className="expense-dialog-eyebrow">EXPENSE TRACKER</p>
            <h2 id="expense-dialog-title">Add expense</h2>
          </div>
          <button className="dialog-close" type="button" onClick={onClose} aria-label="Close expense form">
            ×
          </button>
        </header>

        <form className="expense-form" onSubmit={handleSubmit}>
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

          <div className="expense-field">
            <label htmlFor="expense-category">Broad category</label>
            <div className="expense-select-row">
              <select
                id="expense-category"
                value={categoryId}
                onChange={(event) => {
                  setCategoryId(event.target.value)
                  setSubcategoryId('')
                  setAddingSubcategory(false)
                }}
                required
                disabled={loadingCategories}
              >
                <option value="">{loadingCategories ? 'Loading categories…' : 'Choose a category'}</option>
                {categories.map((category) => (
                  <option value={category.id} key={category.id}>{category.name}</option>
                ))}
              </select>
              <button
                className="text-action"
                type="button"
                onClick={() => {
                  setAddingCategory((isAdding) => !isAdding)
                  setAddingSubcategory(false)
                }}
              >
                + Add
              </button>
            </div>
            {addingCategory && (
              <div className="inline-add-form">
                <input
                  aria-label="New broad category name"
                  placeholder="New category name"
                  value={newCategory}
                  onChange={(event) => setNewCategory(event.target.value)}
                  maxLength={80}
                />
                <button
                  type="button"
                  onClick={() => void handleAddCategory()}
                  disabled={!newCategory.trim()}
                >
                  Save category
                </button>
              </div>
            )}
          </div>

          <div className="expense-field">
            <label htmlFor="expense-subcategory">Subcategory</label>
            <div className="expense-select-row">
              <select
                id="expense-subcategory"
                value={subcategoryId}
                onChange={(event) => setSubcategoryId(event.target.value)}
                required
                disabled={!selectedCategory}
              >
                <option value="">
                  {selectedCategory ? 'Choose a subcategory' : 'Choose a broad category first'}
                </option>
                {subcategories.map((subcategory) => (
                  <option value={subcategory.id} key={subcategory.id}>{subcategory.name}</option>
                ))}
              </select>
              {selectedCategory && (
                <button
                  className="text-action"
                  type="button"
                  onClick={() => {
                    setAddingSubcategory((isAdding) => !isAdding)
                    setAddingCategory(false)
                  }}
                >
                  + Add
                </button>
              )}
            </div>
            {addingSubcategory && selectedCategory && (
              <div className="inline-add-form">
                <input
                  aria-label="New subcategory name"
                  placeholder={`New ${selectedCategory.name} subcategory`}
                  value={newSubcategory}
                  onChange={(event) => setNewSubcategory(event.target.value)}
                  maxLength={80}
                />
                <button
                  type="button"
                  onClick={() => void handleAddSubcategory()}
                  disabled={!newSubcategory.trim()}
                >
                  Save subcategory
                </button>
              </div>
            )}
          </div>

          <label className="expense-field">
            <span>Description</span>
            <textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="What was this expense for?"
              maxLength={1000}
              rows={3}
              required
            />
          </label>

          <label className="expense-field">
            <span>Amount {mode === 'spread' && '· total for period'}</span>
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
            {amount && amountCents === null && (
              <span className="field-hint">Enter a positive amount with up to two decimal places.</span>
            )}
          </label>

          {error && <p className="form-message form-error" role="alert">{error}</p>}
          {savedMessage && <p className="form-message form-success" role="status" data-sensitive>{savedMessage}</p>}

          <footer className="expense-form-actions">
            <input
              ref={csvInputRef}
              className="visually-hidden"
              type="file"
              accept=".csv,text/csv"
              aria-label="Choose expenses CSV file"
              aria-hidden="true"
              tabIndex={-1}
              onChange={(event) => void handleCsvSelected(event)}
            />
            <button
              className="import-csv-button"
              type="button"
              onClick={() => csvInputRef.current?.click()}
              disabled={importing || saving}
            >
              {importing ? 'Importing CSV…' : 'Import CSV'}
            </button>
            <button className="cancel-button" type="button" onClick={onClose} disabled={importing || saving}>Cancel</button>
            <button className="save-expense-button" type="submit" disabled={saving || importing || !amountCents || invalidSpread || loadingCategories || !subcategoryId || !selectedCategory}>
              {saving ? 'Saving…' : 'Save expense'}
            </button>
          </footer>
          <p className="csv-import-hint">
            CSV columns: Date, Broad Category, Subcategory, Description, Amount.
            Dates must include a day (YYYY-MM-DD or M/D/YYYY); amounts are in dollars.
          </p>
        </form>
      </section>
    </div>
  )
}
