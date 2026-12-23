import { useEffect, useMemo, useRef, useState } from 'react'
import { formatExactCurrency, sensitiveDisplayText } from '../types/finance'
import { usePrivacyMode } from '../context/usePrivacyMode'

type Granularity = 'yearly' | 'monthly'

type TimeSeriesValue = {
  period: string
  valueCents: number
}

type ChartDatum = TimeSeriesValue & {
  label: string
  axisLabel: string
}

type ActiveBar = {
  index: number
  x: number
  y: number
}

const chartHeight = 278
const chartMargins = { left: 58, right: 16, top: 16, bottom: 52 }
const dateFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
})
const shortDateFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  timeZone: 'UTC',
})

function monthDate(period: string) {
  return new Date(`${period}-01T00:00:00Z`)
}

function monthDifference(first: string, last: string) {
  const [firstYear, firstMonth] = first.split('-').map(Number)
  const [lastYear, lastMonth] = last.split('-').map(Number)
  return (lastYear - firstYear) * 12 + lastMonth - firstMonth
}

function monthRange(first: string, last: string) {
  const result: string[] = []
  const [firstYear, firstMonth] = first.split('-').map(Number)
  const count = monthDifference(first, last)
  for (let offset = 0; offset <= count; offset += 1) {
    const date = new Date(Date.UTC(firstYear, firstMonth - 1 + offset, 1))
    result.push(`${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`)
  }
  return result
}

function monthLabel(period: string) {
  return dateFormatter.format(monthDate(period))
}

function shortMonthLabel(period: string) {
  return shortDateFormatter.format(monthDate(period))
}

function compactCurrency(valueCents: number) {
  const dollars = valueCents / 100
  const sign = dollars < 0 ? '-' : ''
  const amount = Math.abs(dollars)
  const units: [number, string][] = [
    [1_000_000_000, 'b'],
    [1_000_000, 'm'],
    [1_000, 'k'],
  ]
  const unit = units.find(([threshold]) => amount >= threshold)
  if (!unit) return `${sign}$${Math.round(amount).toLocaleString('en-US')}`
  const [threshold, suffix] = unit
  const scaled = amount / threshold
  return `${sign}$${Number(scaled.toFixed(1))}${suffix}`
}

function niceStep(range: number, targetIntervals: number) {
  const rawStep = range / Math.max(1, targetIntervals)
  if (!Number.isFinite(rawStep) || rawStep <= 0) return 1
  const magnitude = 10 ** Math.floor(Math.log10(rawStep))
  const normalized = rawStep / magnitude
  const factor = normalized <= 1
    ? 1
    : normalized <= 2
      ? 2
      : normalized <= 2.5
        ? 2.5
        : normalized <= 5
          ? 5
          : 10
  return factor * magnitude
}

function getAxisTicks(values: number[]) {
  const minimum = Math.min(0, ...values)
  let maximum = Math.max(0, ...values)
  if (minimum === 0 && maximum === 0) maximum = 10_000
  const step = niceStep(maximum - minimum || 1, 4)
  const lower = Math.floor(minimum / step) * step
  const upper = Math.ceil(maximum / step) * step
  const ticks: number[] = []
  for (let value = lower; value <= upper + step * 0.001; value += step) {
    ticks.push(Math.abs(value) < step * 0.000001 ? 0 : value)
  }
  return ticks.length ? ticks : [0]
}

function evenlySpacedIndexes(count: number, limit: number) {
  if (count <= limit) return Array.from({ length: count }, (_, index) => index)
  if (limit === 1) return [0]
  return Array.from({ length: limit }, (_, index) =>
    Math.round(index * (count - 1) / (limit - 1)),
  )
}

function xAxisIndexes(data: ChartDatum[], yearly: boolean, availableWidth: number) {
  const longestLabel = Math.max(1, ...data.map((item) => item.axisLabel.length))
  const maxLabels = Math.max(3, Math.min(10, Math.floor(availableWidth / (longestLabel * 6 + 10))))
  if (data.length <= maxLabels) return data.map((_, index) => index)
  if (!yearly) {
    const yearBoundaries = data
      .map((item, index) => ({ item, index }))
      .filter(({ item }) => item.period.endsWith('-01'))
      .map(({ index }) => index)
    if (yearBoundaries.length >= 2 && yearBoundaries.length <= maxLabels) return yearBoundaries
  }
  return evenlySpacedIndexes(data.length, maxLabels)
}

function buildChartData(
  values: TimeSeriesValue[],
  year: string,
  month: string,
  granularity: Granularity,
): ChartDatum[] {
  if (values.length === 0) return []
  const totals = new Map<string, number>()
  for (const item of values) {
    if (Number.isFinite(item.valueCents)) {
      totals.set(item.period, (totals.get(item.period) ?? 0) + item.valueCents)
    }
  }
  const periods = [...totals.keys()].sort()
  if (periods.length === 0) return []

  const firstYear = Number(periods[0].slice(0, 4))
  const lastYear = Number(periods[periods.length - 1].slice(0, 4))
  const multipleYears = firstYear !== lastYear

  if (year === 'all' && month !== 'all') {
    const monthNumber = month.padStart(2, '0')
    return Array.from({ length: lastYear - firstYear + 1 }, (_, index) => {
      const currentYear = String(firstYear + index)
      const period = `${currentYear}-${monthNumber}`
      return {
        period,
        valueCents: totals.get(period) ?? 0,
        label: monthLabel(period),
        axisLabel: `${shortMonthLabel(period)} '${currentYear.slice(-2)}`,
      }
    })
  }

  if (granularity === 'yearly') {
    return Array.from({ length: lastYear - firstYear + 1 }, (_, index) => {
      const currentYear = String(firstYear + index)
      const valueCents = [...totals].reduce(
        (sum, [period, value]) => sum + (period.startsWith(`${currentYear}-`) ? value : 0),
        0,
      )
      return {
        period: currentYear,
        valueCents,
        label: currentYear,
        axisLabel: currentYear,
      }
    })
  }

  const selectedMonths = month === 'all'
    ? year === 'all'
      ? monthRange(periods[0], periods[periods.length - 1])
      : Array.from({ length: 12 }, (_, index) => `${year}-${String(index + 1).padStart(2, '0')}`)
    : [`${year}-${month.padStart(2, '0')}`]

  return selectedMonths.map((period) => {
    const currentYear = period.slice(0, 4)
    const displayYear = year === 'all' && multipleYears
    return {
      period,
      valueCents: totals.get(period) ?? 0,
      label: monthLabel(period),
      axisLabel: displayYear ? `${shortMonthLabel(period)} '${currentYear.slice(-2)}` : shortMonthLabel(period),
    }
  })
}

export function TimeSeriesBarChart({
  values,
  year,
  month,
  title,
  description,
  emptyMessage,
  positiveColor = '#75ad83',
  negativeColor = '#d87970',
  className = '',
  ariaLabel,
}: {
  values: TimeSeriesValue[]
  year: string
  month: string
  title: string
  description: string
  emptyMessage: string
  positiveColor?: string
  negativeColor?: string
  className?: string
  ariaLabel: string
}) {
  const { privacyMode } = usePrivacyMode()
  const plotRef = useRef<HTMLDivElement>(null)
  const [plotWidth, setPlotWidth] = useState(800)
  const [selectedGranularity, setSelectedGranularity] = useState<Granularity | null>(null)
  const [activeBar, setActiveBar] = useState<ActiveBar | null>(null)

  useEffect(() => {
    const element = plotRef.current
    if (!element) return

    const updateWidth = () => {
      const nextWidth = Math.round(element.getBoundingClientRect().width)
      if (nextWidth > 0) setPlotWidth(nextWidth)
    }
    updateWidth()
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateWidth)
      return () => window.removeEventListener('resize', updateWidth)
    }
    const observer = new ResizeObserver(updateWidth)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const periods = useMemo(() => {
    const validPeriods = values
      .map((item) => item.period)
      .filter((period) => /^\d{4}-\d{2}$/.test(period))
      .sort()
    return [...new Set(validPeriods)]
  }, [values])
  const hasMultipleYears = periods.length > 1
    && periods[0].slice(0, 4) !== periods[periods.length - 1].slice(0, 4)
  const spanInMonths = periods.length > 1
    ? monthDifference(periods[0], periods[periods.length - 1])
    : 0
  const automaticGranularity: Granularity = year === 'all'
    && month === 'all'
    && spanInMonths > 24
    ? 'yearly'
    : 'monthly'
  const canToggleGranularity = year === 'all' && month === 'all' && hasMultipleYears
  const granularity = year === 'all' && month !== 'all'
    ? 'yearly'
    : selectedGranularity ?? automaticGranularity
  const chartData = useMemo(
    () => buildChartData(values, year, month, granularity),
    [granularity, month, values, year],
  )
  const axisTicks = getAxisTicks(chartData.map((item) => item.valueCents))
  const yMinimum = axisTicks[0] ?? 0
  const yMaximum = axisTicks[axisTicks.length - 1] ?? 1
  const chartWidth = Math.max(plotWidth, 320)
  const plotLeft = chartMargins.left
  const plotRight = chartWidth - chartMargins.right
  const plotTop = chartMargins.top
  const plotBottom = chartHeight - chartMargins.bottom
  const plotHeight = plotBottom - plotTop
  const plotRange = yMaximum - yMinimum || 1
  const yPosition = (value: number) =>
    plotBottom - ((value - yMinimum) / plotRange) * plotHeight
  const zeroY = yPosition(0)
  const slotWidth = chartData.length ? (plotRight - plotLeft) / chartData.length : 0
  const visibleLabels = new Set(xAxisIndexes(chartData, granularity === 'yearly', plotRight - plotLeft))
  const tooltip = activeBar === null ? null : chartData[activeBar.index]

  function showTooltip(index: number, event: React.PointerEvent<SVGRectElement>) {
    const bounds = plotRef.current?.getBoundingClientRect()
    if (!bounds) return
    setActiveBar({
      index,
      x: event.clientX - bounds.left,
      y: event.clientY - bounds.top,
    })
  }

  function showFocusedTooltip(index: number) {
    const item = chartData[index]
    if (!item) return
    const bounds = plotRef.current?.getBoundingClientRect()
    if (!bounds) return
    const x = plotLeft + (index + 0.5) * slotWidth
    const barTop = yPosition(Math.max(0, item.valueCents))
    setActiveBar({
      index,
      x: (x / chartWidth) * bounds.width,
      y: (barTop / chartHeight) * bounds.height,
    })
  }

  const label = granularity === 'yearly' ? 'Yearly totals' : 'Monthly totals'

  return (
    <section className={`expense-chart-card monthly-chart-card time-series-chart-card ${className}`.trim()}>
      <div className="expense-chart-heading">
        <div>
          <h2>{title}</h2>
          <p>{description} · {label}</p>
        </div>
        {canToggleGranularity && (
          <div className="time-series-granularity" role="group" aria-label="Chart granularity">
            {(['yearly', 'monthly'] as const).map((option) => (
              <button
                type="button"
                key={option}
                className={granularity === option ? 'selected' : ''}
                aria-pressed={granularity === option}
                onClick={() => setSelectedGranularity(option)}
              >
                {option === 'yearly' ? 'Yearly' : 'Monthly'}
              </button>
            ))}
          </div>
        )}
      </div>
      {chartData.length === 0 ? (
        <p className="chart-empty">{emptyMessage}</p>
      ) : (
        <div className="time-series-plot" ref={plotRef}>
          <svg
            className="time-series-svg"
            viewBox={`0 0 ${chartWidth} ${chartHeight}`}
            role="img"
            aria-label={ariaLabel}
          >
            {axisTicks.map((tick) => {
              const y = yPosition(tick)
              return (
                <g key={tick}>
                  <line
                    className={tick === 0 ? 'time-series-zero-line' : 'time-series-gridline'}
                    x1={plotLeft}
                    y1={y}
                    x2={plotRight}
                    y2={y}
                  />
                  <text className="time-series-y-label" x={plotLeft - 9} y={y + 3} textAnchor="end" data-sensitive aria-hidden={privacyMode}>
                    <tspan data-sensitive>{sensitiveDisplayText(compactCurrency(tick), privacyMode)}</tspan>
                  </text>
                </g>
              )
            })}
            {chartData.map((item, index) => {
              const x = plotLeft + index * slotWidth
              const center = x + slotWidth / 2
              const valueY = yPosition(item.valueCents)
              const barY = Math.min(valueY, zeroY)
              const barHeight = Math.abs(zeroY - valueY)
              const barWidth = Math.min(32, Math.max(1, slotWidth * 0.68))
              const active = activeBar?.index === index
              return (
                <g key={item.period}>
                  {active && (
                    <rect
                      className="time-series-hover-column"
                      x={x}
                      y={plotTop}
                      width={slotWidth}
                      height={plotBottom - plotTop}
                      rx="4"
                    />
                  )}
                  <rect
                    className="time-series-bar"
                    x={center - barWidth / 2}
                    y={barHeight === 0 ? zeroY - 1 : barY}
                    width={barWidth}
                    height={Math.max(barHeight, 1)}
                    rx="3"
                    fill={item.valueCents < 0 ? negativeColor : positiveColor}
                    tabIndex={0}
                    role="graphics-symbol"
                    aria-label={privacyMode
                      ? `${item.label}: financial value hidden`
                      : `${item.label}: ${formatExactCurrency(item.valueCents)}`}
                    onPointerEnter={(event) => showTooltip(index, event)}
                    onPointerMove={(event) => showTooltip(index, event)}
                    onPointerLeave={() => setActiveBar(null)}
                    onFocus={() => showFocusedTooltip(index)}
                    onBlur={() => setActiveBar(null)}
                  />
                  {visibleLabels.has(index) && (
                    <text
                      className="time-series-x-label"
                      x={center}
                      y={plotBottom + 23}
                      textAnchor="middle"
                    >
                      {item.axisLabel}
                    </text>
                  )}
                </g>
              )
            })}
          </svg>
          {tooltip && activeBar && (
            <div
              className="time-series-tooltip"
              role="tooltip"
              style={{
                left: `${Math.min(Math.max(activeBar.x, 100), Math.max(100, plotWidth - 100))}px`,
                top: `${Math.max(8, activeBar.y - 10)}px`,
              }}
            >
              <strong>{tooltip.label}</strong>
              <span data-sensitive>{sensitiveDisplayText(formatExactCurrency(tooltip.valueCents), privacyMode)}</span>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
