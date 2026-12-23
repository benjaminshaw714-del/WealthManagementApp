import { useState, type FormEvent } from 'react'
import type { ForecastRequest, ForecastResult } from '../types/finance'

export function ForecastDialog({
  title,
  onForecast,
  onClose,
  onSaved,
}: {
  title: string
  onForecast: (request: ForecastRequest) => Promise<ForecastResult>
  onClose: () => void
  onSaved: () => void
}) {
  const currentYear = new Date().getFullYear()
  const [sourceYear, setSourceYear] = useState(String(currentYear - 1))
  const [targetYear, setTargetYear] = useState(String(currentYear))
  const [adjustment, setAdjustment] = useState('0')
  const [replaceExisting, setReplaceExisting] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const source = Number(sourceYear)
    const target = Number(targetYear)
    const percent = Number(adjustment)
    if (!Number.isInteger(source) || !Number.isInteger(target) || source === target || !Number.isFinite(percent)) {
      setError('Enter different valid years and a valid adjustment.')
      return
    }

    setSaving(true)
    setError('')
    setMessage('')
    try {
      const result = await onForecast({
        source_year: source,
        target_year: target,
        adjustment_percent: percent,
        replace_existing_estimates: replaceExisting,
      })
      setMessage(`Created ${result.created_count} estimates and replaced ${result.replaced_count} existing estimates.`)
      onSaved()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not create forecast.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section className="expense-dialog income-dialog forecast-dialog" role="dialog" aria-modal="true" aria-labelledby="forecast-dialog-title">
        <header className="expense-dialog-header">
          <div>
            <p className="expense-dialog-eyebrow">{title.toUpperCase()}</p>
            <h2 id="forecast-dialog-title">Forecast from prior year</h2>
          </div>
          <button className="dialog-close" type="button" onClick={onClose} aria-label="Close forecast dialog">×</button>
        </header>
        <form className="expense-form" onSubmit={(event) => void submit(event)}>
          <div className="income-month-fields">
            <label className="expense-field">
              <span>Source year</span>
              <input type="number" min="1" max="9998" value={sourceYear} onChange={(event) => setSourceYear(event.target.value)} required />
            </label>
            <label className="expense-field">
              <span>Target year</span>
              <input type="number" min="2" max="9998" value={targetYear} onChange={(event) => setTargetYear(event.target.value)} required />
            </label>
          </div>
          <label className="expense-field">
            <span>Adjustment (%)</span>
            <input data-sensitive type="number" step="any" value={adjustment} onChange={(event) => setAdjustment(event.target.value)} required />
          </label>
          <label className="estimate-option">
            <input type="checkbox" checked={replaceExisting} onChange={(event) => setReplaceExisting(event.target.checked)} />
            <span>Replace existing estimates in the target year</span>
          </label>
          <p className="field-hint">Actual transactions are preferred per category; estimated transactions are used when no actuals exist for that category.</p>
          {error && <p className="form-message form-error" role="alert">{error}</p>}
          {message && <p className="form-message form-success" role="status">{message}</p>}
          <footer className="expense-form-actions">
            <button className="cancel-button" type="button" onClick={onClose} disabled={saving}>Close</button>
            <button className="save-expense-button" type="submit" disabled={saving}>
              {saving ? 'Forecasting…' : 'Create forecast'}
            </button>
          </footer>
        </form>
      </section>
    </div>
  )
}
