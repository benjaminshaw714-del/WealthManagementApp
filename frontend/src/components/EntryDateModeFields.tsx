import { formatExactCurrency } from '../types/finance'
import { spreadMonthCount } from './monthRange'

export type EntryMode = 'single' | 'spread'

export function EntryDateModeFields({
  mode,
  onModeChange,
  date,
  onDateChange,
  startMonth,
  endMonth,
  onStartMonthChange,
  onEndMonthChange,
  amountCents,
}: {
  mode: EntryMode
  onModeChange: (mode: EntryMode) => void
  date: string
  onDateChange: (date: string) => void
  startMonth: string
  endMonth: string
  onStartMonthChange: (month: string) => void
  onEndMonthChange: (month: string) => void
  amountCents: number | null
}) {
  const monthCount = spreadMonthCount(startMonth, endMonth)
  const monthlyAverage = amountCents !== null && monthCount > 0
    ? Math.floor(amountCents / monthCount)
    : null
  const remainder = amountCents !== null && monthCount > 0
    ? amountCents % monthCount
    : 0

  return (
    <>
      <fieldset className="income-mode-toggle">
        <legend>Entry mode</legend>
        <button type="button" className={mode === 'single' ? 'selected' : ''} aria-pressed={mode === 'single'} onClick={() => onModeChange('single')}>
          Single date
        </button>
        <button type="button" className={mode === 'spread' ? 'selected' : ''} aria-pressed={mode === 'spread'} onClick={() => onModeChange('spread')}>
          Spread across months
        </button>
      </fieldset>

      {mode === 'single' ? (
        <label className="expense-field">
          <span>Date</span>
          <input type="date" value={date} onChange={(event) => onDateChange(event.target.value)} required />
        </label>
      ) : (
        <>
          <div className="income-month-fields">
            <label className="expense-field">
              <span>Start month</span>
              <input type="month" value={startMonth} max={endMonth || undefined} onChange={(event) => onStartMonthChange(event.target.value)} required />
            </label>
            <label className="expense-field">
              <span>End month</span>
              <input type="month" value={endMonth} min={startMonth || undefined} onChange={(event) => onEndMonthChange(event.target.value)} required />
            </label>
          </div>
          <p className="income-preview" aria-live="polite">
            {monthlyAverage !== null && monthCount > 0 ? (
              <>
                {monthCount} monthly entries of <span data-sensitive>{formatExactCurrency(monthlyAverage)}</span>
                {remainder > 0 && (
                  <>; the final month is <span data-sensitive>{formatExactCurrency(monthlyAverage + remainder)}</span> to account for the remainder</>
                )}.
              </>
            ) : 'Choose a valid month range and total to preview monthly entries.'}
            {amountCents !== null && monthCount > amountCents && (
              <span className="field-hint">The total must provide at least one cent for each month.</span>
            )}
          </p>
        </>
      )}
    </>
  )
}
