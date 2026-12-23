import { sankey, sankeyLinkHorizontal } from 'd3-sankey'
import type {
  DashboardSummary,
  InvestmentPortfolio,
  WealthHistoryPoint,
} from '../types/finance'
import { formatCurrency, sensitiveDisplayText } from '../types/finance'
import { usePrivacyMode } from '../context/usePrivacyMode'

type ViewMode = 'sankey' | 'tank' | 'line'
type FlowNode = { id: string; name: string; kind: 'source' | 'income' | 'expense' | 'tax' | 'investment' | 'retained' }
type FlowLink = { source: string | FlowNode; target: string | FlowNode; value: number }
type ModuleId = 'expenses' | 'taxes' | 'investments'

export function FlowVisualization({ summary, view, history, portfolio, onNavigate }: {
  summary: DashboardSummary
  view: ViewMode
  history: WealthHistoryPoint[]
  portfolio: InvestmentPortfolio | null
  onNavigate: (module: ModuleId) => void
}) {
  const { privacyMode } = usePrivacyMode()
  if (view === 'tank') {
    return <TankVisualization summary={summary} privacyMode={privacyMode} />
  }
  if (view === 'line') {
    return <WealthLineVisualization points={history} portfolioHistory={portfolio?.history ?? []} privacyMode={privacyMode} />
  }

  const otherFunds = summary.fundingGapCents

  const nodes: FlowNode[] = [
    ...summary.income.map((item) => ({
      id: `income-${item.category}`,
      name: item.category,
      kind: 'source' as const,
    })),
    { id: 'total-income', name: 'Total income', kind: 'income' },
    ...(otherFunds > 0
      ? [{ id: 'other-funds', name: 'Other funds', kind: 'source' as const }]
      : []),
    ...(summary.investmentWithdrawalsCents > 0
      ? [{ id: 'investment-withdrawals', name: 'Investment withdrawals', kind: 'source' as const }]
      : []),
    { id: 'available-funds', name: 'Available funds', kind: 'income' },
    { id: 'expenses', name: 'Expenses', kind: 'expense' },
    { id: 'taxes', name: 'Taxes', kind: 'tax' },
    { id: 'investments', name: 'Investments', kind: 'investment' },
    { id: 'cash-retained', name: 'Cash Retained', kind: 'retained' },
  ]
  const links: FlowLink[] = [
    ...summary.income.map((item) => ({
      source: `income-${item.category}`,
      target: 'total-income',
      value: item.amountCents / 100,
    })),
    {
      source: 'total-income',
      target: 'available-funds',
      value: summary.incomeCents / 100,
    },
    ...(otherFunds > 0
      ? [{
        source: 'other-funds',
        target: 'available-funds',
        value: otherFunds / 100,
      }]
      : []),
    ...(summary.investmentWithdrawalsCents > 0
      ? [{
        source: 'investment-withdrawals',
        target: 'available-funds',
        value: summary.investmentWithdrawalsCents / 100,
      }]
      : []),
    {
      source: 'available-funds',
      target: 'expenses',
      value: summary.expenseCents / 100,
    },
    {
      source: 'available-funds',
      target: 'taxes',
      value: summary.taxCents / 100,
    },
    {
      source: 'available-funds',
      target: 'investments',
      value: summary.investmentContributionsCents / 100,
    },
    {
      source: 'available-funds',
      target: 'cash-retained',
      value: Math.max(0, summary.retainedCents) / 100,
    },
  ]
  const graph = sankey<FlowNode, FlowLink>()
    .nodeId((node) => node.id)
    .nodeWidth(12)
    .nodePadding(16)
    .nodeSort(null)
    .extent([[160, 8], [760, 340]])({ nodes, links })
  const linkPath = sankeyLinkHorizontal<FlowNode, FlowLink>()

  return (
    <div className="sankey-visualization">
      <svg className="sankey-svg" viewBox="0 0 940 360" role="group" aria-labelledby="sankey-title sankey-description">
        <title id="sankey-title">Cash flow with investment contributions and withdrawals</title>
        <desc id="sankey-description">
          A flow diagram showing income and investment withdrawals combining as available funds, then dividing into expenses, taxes, investment contributions, retained cash, and any funding gap.
        </desc>
        {graph.links.map((link, index) => {
          const target = typeof link.target === 'string' ? undefined : link.target
          const kind = target?.kind ?? 'income'
          return (
            <path
              className={`flow-link flow-${kind}`}
              d={linkPath(link) ?? ''}
              key={`${link.index ?? index}`}
              strokeWidth={Math.max(1, link.width ?? 1)}
            >
              <title>{privacyMode
                ? `${link.source && typeof link.source !== 'string' ? link.source.name : ''} → ${target?.name ?? ''}: financial value hidden`
                : `${link.source && typeof link.source !== 'string' ? link.source.name : ''} → ${target?.name ?? ''}: ${formatCurrency(link.value * 100)}`}</title>
            </path>
          )
        })}
        {graph.nodes.map((node) => {
          const x = node.x0 ?? 0
          const y = node.y0 ?? 0
          const width = (node.x1 ?? x) - x
          const height = Math.max(2, (node.y1 ?? y) - y)
          const labelX = x - 10
          const module = node.kind === 'expense'
            ? 'expenses'
            : node.kind === 'tax'
              ? 'taxes'
              : node.kind === 'investment' ? 'investments' : null
          const activate = () => {
            if (module) onNavigate(module)
          }
          return (
            <g
              className={module ? 'flow-destination-clickable' : undefined}
              key={node.id}
              role={module ? 'button' : undefined}
              tabIndex={module ? 0 : undefined}
              aria-label={module ? `Open ${node.name} module` : undefined}
              onClick={module ? activate : undefined}
              onKeyDown={module ? (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault()
                  activate()
                }
              } : undefined}
            >
              <rect className={`flow-node node-${node.kind}`} x={x} y={y} width={width} height={height} rx="4">
                <title>{privacyMode ? node.name : `${node.name}: ${formatCurrency((node.value ?? 0) * 100)}`}</title>
              </rect>
              <text
                className="flow-node-label"
                x={labelX}
                y={y + height / 2}
                textAnchor="end"
                dominantBaseline="middle"
              >
                <tspan>{node.name}: </tspan>
                <tspan className="flow-node-value" data-sensitive aria-hidden={privacyMode}>
                  {sensitiveDisplayText(formatCurrency((node.value ?? 0) * 100), privacyMode)}
                </tspan>
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

function WealthLineVisualization({
  points,
  portfolioHistory,
  privacyMode,
}: {
  points: WealthHistoryPoint[]
  portfolioHistory: InvestmentPortfolio['history']
  privacyMode: boolean
}) {
  const chart = { left: 90, right: 940, top: 28, bottom: 370 }
  const wealthSeries = points.map((point) => ({
    date: `${point.month}-01`,
    valueCents: point.wealthCents,
    label: point.label,
  }))
  const portfolioSeries = portfolioHistory.map((point) => ({
    date: point.date,
    valueCents: point.valueCents,
    label: point.date,
  }))
  const values = [
    0,
    ...wealthSeries.map((point) => point.valueCents),
    ...portfolioSeries.map((point) => point.valueCents),
  ]
  const minimum = Math.min(...values)
  const maximum = Math.max(...values)
  const range = Math.max(maximum - minimum, 10000)
  const padding = range * 0.12
  const yMin = minimum < 0 ? minimum - padding : 0
  const yMax = maximum + padding
  const yRange = Math.max(1, yMax - yMin)
  const dateValues = [...wealthSeries, ...portfolioSeries].map((point) => Date.parse(`${point.date}T00:00:00Z`))
  const dateMin = Math.min(...dateValues)
  const dateMax = Math.max(...dateValues)
  const x = (date: string) => chart.left + (
    dateMax <= dateMin
      ? (chart.right - chart.left) / 2
      : ((Date.parse(`${date}T00:00:00Z`) - dateMin) / (dateMax - dateMin)) * (chart.right - chart.left)
  )
  const y = (value: number) => chart.bottom - ((value - yMin) / yRange) * (chart.bottom - chart.top)
  const getPath = (series: typeof wealthSeries) => series.map((point, index) =>
    `${index === 0 ? 'M' : 'L'} ${x(point.date)} ${y(point.valueCents)}`,
  ).join(' ')
  const gridValues = Array.from({ length: 5 }, (_, index) => yMin + (yRange * index) / 4)
  const dateLabel = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString('en-US', {
    month: 'short',
    year: '2-digit',
  })

  return (
    <div className="wealth-line-visualization">
      <svg className="wealth-line-svg" viewBox="0 0 1000 430" role="img" aria-labelledby="wealth-line-title wealth-line-description">
        <title id="wealth-line-title">Wealth and portfolio value over time</title>
        <desc id="wealth-line-description">
          Line chart comparing cumulative period wealth change, after income, expenses, taxes, and investment gain or loss, with the market value of the investment portfolio over time.
        </desc>
        <text className="wealth-axis-title" x="24" y="200" transform="rotate(-90 24 200)">WEALTH</text>
        {gridValues.map((value, index) => {
          const gridY = y(value)
          return (
            <g key={index}>
              <line className="wealth-grid-line" x1={chart.left} y1={gridY} x2={chart.right} y2={gridY} />
              <text className="wealth-y-label" x={chart.left - 12} y={gridY + 4} textAnchor="end" data-sensitive aria-hidden={privacyMode}>
                {sensitiveDisplayText(formatAxisCurrency(value), privacyMode)}
              </text>
            </g>
          )
        })}
        <line className="wealth-axis-line" x1={chart.left} y1={chart.top} x2={chart.left} y2={chart.bottom} />
        <line className="wealth-axis-line" x1={chart.left} y1={chart.bottom} x2={chart.right} y2={chart.bottom} />
        {wealthSeries.length > 1 && <path className="wealth-line-path" d={getPath(wealthSeries)} />}
        {portfolioSeries.length > 1 && <path className="portfolio-value-line-path" d={getPath(portfolioSeries)} />}
        {wealthSeries.map((point) => (
          <g className="wealth-point" key={point.date}>
            <circle cx={x(point.date)} cy={y(point.valueCents)} r="5">
              <title>{privacyMode
                ? `${point.label} ${point.date.slice(0, 4)} period wealth: financial value hidden`
                : `${point.label} ${point.date.slice(0, 4)} period wealth: ${formatCurrency(point.valueCents)}`}</title>
            </circle>
          </g>
        ))}
        {portfolioSeries.map((point) => (
          <g className="portfolio-value-point" key={point.date}>
            <circle cx={x(point.date)} cy={y(point.valueCents)} r="3.5">
              <title>{privacyMode
                ? `${point.label}: portfolio value hidden`
                : `${point.label}: Portfolio value ${formatCurrency(point.valueCents)}`}</title>
            </circle>
          </g>
        ))}
        <text className="wealth-x-label" x={chart.left} y={chart.bottom + 24} textAnchor="start">
          {dateValues.length > 0 ? dateLabel(new Date(dateMin).toISOString().slice(0, 10)) : ''}
        </text>
        <text className="wealth-x-label" x={chart.right} y={chart.bottom + 24} textAnchor="end">
          {dateValues.length > 0 ? dateLabel(new Date(dateMax).toISOString().slice(0, 10)) : ''}
        </text>
        <text className="wealth-axis-title" x={(chart.left + chart.right) / 2} y="425" textAnchor="middle">TIME</text>
      </svg>
      <div className="wealth-line-legend">
        <span><i className="wealth-legend-mark" />Period wealth change</span>
        <span><i className="portfolio-legend-mark" />Investment portfolio value</span>
      </div>
      <p className="wealth-line-note">Portfolio values are market valuations; period wealth change is cumulative income minus expenses and taxes plus investment gain/loss.</p>
    </div>
  )
}

function formatAxisCurrency(amountCents: number) {
  const amount = amountCents / 100
  const sign = amount < 0 ? '−' : ''
  return `${sign}$${Math.round(Math.abs(amount) / 1000)}k`
}

function TankVisualization({
  summary,
  privacyMode,
}: {
  summary: DashboardSummary
  privacyMode: boolean
}) {
  const tank = { left: 270, right: 590, top: 130, bottom: 390 }
  const tankCenter = (tank.left + tank.right) / 2
  const tankHeight = tank.bottom - tank.top
  const positiveFlowsCents = summary.incomeCents + summary.investmentWithdrawalsCents
  const portfolioChangeCents = summary.investmentContributionsCents
    - summary.investmentWithdrawalsCents
    + summary.investmentGainLossCents
  const fillRatio = positiveFlowsCents === 0
    ? 0
    : Math.min(1, Math.max(0, summary.retainedCents / positiveFlowsCents))
  const waterTop = tank.bottom - tankHeight * fillRatio
  const wealthLabelY = Math.min(tank.bottom - 34, Math.max(tank.top + 90, waterTop + 54))
  const wealthLabelColor = fillRatio > 0.18 ? '#ffffff' : '#385544'

  return (
    <div className="tank-visualization">
      <svg
        className="pfd-svg"
        viewBox="0 0 1000 530"
        role="img"
        aria-labelledby="tank-title tank-description"
      >
        <title id="tank-title">Cash tank and investment reactor mass balance</title>
        <desc id="tank-description">
          Income and investment withdrawals flow into the cash tank. Expenses, taxes, and contributions flow out. The investment reactor shows portfolio value and period gain or loss.
          {privacyMode
            ? 'Cash retained and total wealth change values are hidden.'
            : `Cash retained is ${formatCurrency(summary.retainedCents)}; total wealth change is ${formatCurrency(summary.wealthCents)}.`}
        </desc>
        <defs>
          <clipPath id="wealth-tank-clip">
            <path d={`M${tank.left} 140 C${tank.left} 126 ${tank.right} 126 ${tank.right} 140 L${tank.right} 350 Q${tank.right} 390 ${tankCenter} 390 Q${tank.left} 390 ${tank.left} 350 Z`} />
          </clipPath>
        </defs>

        {summary.income.map((source, index) => {
          const rowY = 180 + (index - (summary.income.length - 1) / 2) * 58
          const pipeY = rowY + 22
          return (
            <g className="pfd-income" key={source.category}>
              <path className="pfd-pipe-base" d={`M20 ${pipeY} H${tank.left - 20}`} />
              <path className="pfd-pipe-flow" d={`M20 ${pipeY} H${tank.left - 20}`} />
              <path className="pfd-arrowhead pfd-income-arrowhead" d={`M${tank.left - 20} ${pipeY - 8} L${tank.left} ${pipeY} L${tank.left - 20} ${pipeY + 8} Z`} />
              <text className="pfd-flow-label" x={(20 + tank.left - 20) / 2} y={pipeY} textAnchor="middle" dominantBaseline="middle">
                <><tspan>{source.category}: </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(source.amountCents), privacyMode)}</tspan></>
              </text>
            </g>
          )
        })}

        <g className="pfd-contribution">
          <path className="pfd-pipe-base" d={`M${tank.right} 225 H755`} />
          <path className="pfd-pipe-flow" d={`M${tank.right} 225 H755`} />
          <path className="pfd-arrowhead pfd-investment-arrowhead" d="M737 217 L755 225 L737 233 Z" />
          <text className="pfd-flow-name pfd-center" x="675" y="195">Contributions</text>
          <text className="pfd-flow-value pfd-center" x="675" y="212" data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.investmentContributionsCents), privacyMode)}</text>
        </g>

        <g className="pfd-withdrawal">
          <path className="pfd-pipe-base" d={`M755 320 H${tank.right}`} />
          <path className="pfd-pipe-flow" d={`M755 320 H${tank.right}`} />
          <path className="pfd-arrowhead pfd-withdrawal-arrowhead" d={`M${tank.right + 18} 312 L${tank.right} 320 L${tank.right + 18} 328 Z`} />
          <text className="pfd-flow-name pfd-center" x="675" y="347">Withdrawals</text>
          <text className="pfd-flow-value pfd-center" x="675" y="364" data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.investmentWithdrawalsCents), privacyMode)}</text>
        </g>

        <g clipPath="url(#wealth-tank-clip)">
          <rect className="pfd-water" x={tank.left} y={waterTop} width={tank.right - tank.left} height={tank.bottom - waterTop} />
          {fillRatio > 0 && (
            <ellipse className="pfd-water-surface" cx={tankCenter} cy={waterTop} rx={(tank.right - tank.left) / 2} ry="12" />
          )}
        </g>

        <path className="pfd-tank-outline" d={`M${tank.left} 140 C${tank.left} 126 ${tank.right} 126 ${tank.right} 140 L${tank.right} 350 Q${tank.right} 390 ${tankCenter} 390 Q${tank.left} 390 ${tank.left} 350 Z`} />
        <ellipse className="pfd-tank-rim" cx={tankCenter} cy="140" rx={(tank.right - tank.left) / 2} ry="14" />
        <text className="pfd-wealth-label" x={tankCenter} y={wealthLabelY - 15} fill={wealthLabelColor}>CASH RETAINED</text>
        <text className="pfd-wealth-value" x={tankCenter} y={wealthLabelY + 13} fill={wealthLabelColor} data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.retainedCents), privacyMode)}</text>

        <g>
          <rect className="pfd-reactor" x="755" y="185" width="220" height="180" rx="18" />
          <path className="pfd-reactor-rim" d="M755 205 Q865 180 975 205 M755 345 Q865 370 975 345" />
          <text className="pfd-reactor-title" x="865" y="225">INVESTMENT REACTOR</text>
          <text className="pfd-reactor-value" x="865" y="258">PORTFOLIO VALUE</text>
          <text className="pfd-flow-value pfd-center" x="865" y="278" data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.portfolioValueCents), privacyMode)}</text>
          <text className="pfd-reactor-value" x="865" y="310">PERIOD GAIN / LOSS</text>
          <text className="pfd-flow-value pfd-center" x="865" y="332" data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.investmentGainLossCents), privacyMode)}</text>
        </g>

        <g className="pfd-expense">
          <path className="pfd-pipe-base" d={`M${tank.right - 100} ${tank.bottom} V405 H765`} />
          <path className="pfd-pipe-flow" d={`M${tank.right - 100} ${tank.bottom} V405 H765`} />
          <path className="pfd-arrowhead pfd-expense-arrowhead" d="M765 397 L783 405 L765 413 Z" />
          <text className="pfd-flow-label pfd-expense-label" x={(tank.right + 560) / 2} y="405" textAnchor="middle" dominantBaseline="middle">
            <tspan>Expenses: </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.expenseCents), privacyMode)}</tspan>
          </text>
        </g>

        <g className="pfd-tax">
          <path className="pfd-pipe-base" d={`M${tank.right - 200} ${tank.bottom} V435 H765`} />
          <path className="pfd-pipe-flow" d={`M${tank.right - 200} ${tank.bottom} V435 H765`} />
          <path className="pfd-arrowhead pfd-tax-arrowhead" d="M765 427 L783 435 L765 443 Z" />
          <text className="pfd-flow-label pfd-tax-label" x={(tank.right + 560) / 2} y="435" textAnchor="middle" dominantBaseline="middle">
            <tspan>Taxes: </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.taxCents), privacyMode)}</tspan>
          </text>
        </g>

        <text className="pfd-formula" x="500" y="480" textAnchor="middle">
          <tspan>Cash: Income − Expenses − Taxes − Contributions + Withdrawals = </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.retainedCents), privacyMode)}</tspan>
        </text>
        <text className="pfd-formula" x="500" y="497" textAnchor="middle">
          <tspan>Reactor: Contributions − Withdrawals + Gain/Loss = </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(portfolioChangeCents), privacyMode)}</tspan>
        </text>
        <text className="pfd-formula" x="500" y="514" textAnchor="middle">
          <tspan>Total wealth: Income − Expenses − Taxes + Gain/Loss = </tspan><tspan data-sensitive aria-hidden={privacyMode}>{sensitiveDisplayText(formatCurrency(summary.wealthCents), privacyMode)}</tspan>
        </text>
      </svg>
    </div>
  )
}
