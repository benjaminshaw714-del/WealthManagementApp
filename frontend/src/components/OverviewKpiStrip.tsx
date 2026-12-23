import type { DashboardSummary } from '../types/finance'
import { formatCurrency } from '../types/finance'

type DeltaMetric = {
  value: number | null
  favorableWhenPositive: boolean
  unit: 'percent' | 'points'
}

function DeltaPill({
  metric,
  comparisonLabel,
}: {
  metric: DeltaMetric
  comparisonLabel?: string
}) {
  if (metric.value === null || comparisonLabel === undefined) {
    return <span className="overview-kpi-delta overview-kpi-delta-muted">—</span>
  }

  const roundedValue = Number(metric.value.toFixed(1))
  const neutral = roundedValue === 0
  const favorable = metric.favorableWhenPositive ? roundedValue > 0 : roundedValue < 0
  const className = neutral
    ? 'overview-kpi-delta-neutral'
    : favorable
      ? 'overview-kpi-delta-positive'
      : 'overview-kpi-delta-negative'
  const deltaLabel = metric.unit === 'points'
    ? `${roundedValue > 0 ? '+' : ''}${roundedValue.toFixed(1)} pp`
    : `${roundedValue > 0 ? '↑' : roundedValue < 0 ? '↓' : '→'} ${Math.abs(roundedValue).toFixed(1)}%`

  return (
    <span className={`overview-kpi-delta ${className}`} data-sensitive>
      {deltaLabel} {comparisonLabel}
    </span>
  )
}

export function OverviewKpiStrip({ summary }: { summary: DashboardSummary }) {
  const comparison = summary.previousPeriodComparison
  const cards = [
    {
      label: 'Savings Rate',
      value: summary.savingsRatePercent === null
        ? '—'
        : `${summary.savingsRatePercent.toFixed(1)}%`,
      tooltip: 'Investment contributions ÷ Income',
      delta: {
        value: comparison?.savingsRateDeltaPoints ?? null,
        favorableWhenPositive: true,
        unit: 'points',
      } satisfies DeltaMetric,
    },
    {
      label: 'Effective Tax Rate',
      value: summary.effectiveTaxRatePercent === null
        ? '—'
        : `${summary.effectiveTaxRatePercent.toFixed(1)}%`,
      tooltip: 'Taxes ÷ Income',
      delta: {
        value: comparison?.effectiveTaxRateDeltaPoints ?? null,
        favorableWhenPositive: false,
        unit: 'points',
      } satisfies DeltaMetric,
    },
    {
      label: 'Wealth Change',
      value: formatCurrency(summary.wealthCents),
      delta: {
        value: comparison?.wealthDeltaPercent ?? null,
        favorableWhenPositive: true,
        unit: 'percent',
      } satisfies DeltaMetric,
    },
  ]

  return (
    <section className="overview-kpi-strip" aria-label="Overview key performance indicators">
      {cards.map((card) => (
        <article className="overview-kpi-card" key={card.label}>
          <div className="overview-kpi-label">
            <span>{card.label}</span>
            {card.tooltip && (
              <button
                type="button"
                className="overview-kpi-info"
                title={card.tooltip}
                aria-label={`${card.label} formula: ${card.tooltip}`}
              >
                i
              </button>
            )}
          </div>
          <strong className="overview-kpi-value" data-sensitive>{card.value}</strong>
          <DeltaPill
            metric={card.delta}
            comparisonLabel={comparison?.comparisonLabel}
          />
        </article>
      ))}
    </section>
  )
}
