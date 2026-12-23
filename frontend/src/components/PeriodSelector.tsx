import type { PeriodOption } from '../types/finance'

const months = [
  ['01', 'January'],
  ['02', 'February'],
  ['03', 'March'],
  ['04', 'April'],
  ['05', 'May'],
  ['06', 'June'],
  ['07', 'July'],
  ['08', 'August'],
  ['09', 'September'],
  ['10', 'October'],
  ['11', 'November'],
  ['12', 'December'],
] as const

export function PeriodSelector({
  year,
  month,
  options,
  onYearChange,
  onMonthChange,
}: {
  year: string
  month: string
  options: PeriodOption[]
  onYearChange: (year: string) => void
  onMonthChange: (month: string) => void
}) {
  return (
    <div className="period-selectors" role="group" aria-label="Filter by year and month">
      <label className="period-picker">
        <span className="period-prefix">Year:</span>
        <span className="visually-hidden">Choose a year</span>
        <select value={year} onChange={(event) => onYearChange(event.target.value)}>
          <option value="all">All Years</option>
          {options
            .filter((option) => option.kind === 'year')
            .map((option) => <option value={option.id} key={option.id}>{option.label}</option>)}
        </select>
        <span className="select-chevron" aria-hidden="true">⌄</span>
      </label>
      <label className="period-picker">
        <span className="period-prefix">Month:</span>
        <span className="visually-hidden">Choose a month</span>
        <select value={month} onChange={(event) => onMonthChange(event.target.value)}>
          <option value="all">All Months</option>
          {months.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </select>
        <span className="select-chevron" aria-hidden="true">⌄</span>
      </label>
    </div>
  )
}
