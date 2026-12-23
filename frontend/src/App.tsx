import { useEffect, useState } from 'react'
import { FlowVisualization } from './components/FlowVisualization'
import { OverviewKpiStrip } from './components/OverviewKpiStrip'
import { PeriodSelector } from './components/PeriodSelector'
import {
  getInvestmentPortfolio,
  getAppConfig,
  getPeriodOptions,
  getWealthHistory,
  getWealthSummary,
} from './api/wealth'
import type {
  DashboardSummary,
  InvestmentPortfolio,
  PeriodId,
  PeriodOption,
  WealthHistoryPoint,
} from './types/finance'
import { ExpenseTracker } from './features/expenses/ExpenseTracker'
import { IncomeTracker } from './features/income/IncomeTracker'
import { InvestmentTracker } from './features/investments/InvestmentTracker'
import { TaxTracker } from './features/taxes/TaxTracker'
import { usePrivacyMode } from './context/usePrivacyMode'
import './App.css'

type ViewMode = 'sankey' | 'tank' | 'line'
type ModuleId = 'overview' | 'income' | 'expenses' | 'taxes' | 'investments'
type DashboardState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; summary: DashboardSummary; history: WealthHistoryPoint[] }
type InvestmentDataState<T> =
  | { status: 'loading'; requestKey: string }
  | { status: 'error'; message: string; requestKey: string }
  | { status: 'ready'; value: T; requestKey: string }

const navigation = [
  { id: 'overview', label: 'Overview', icon: '◫' },
  { id: 'income', label: 'Income', icon: '↗' },
  { id: 'expenses', label: 'Expenses', icon: '↘' },
  { id: 'taxes', label: 'Taxes', icon: '％' },
  { id: 'investments', label: 'Investments', icon: '◌' },
] as const

function investmentDateBounds(yearText: string, monthText: string) {
  if (yearText === 'all') return { startDate: null, endDate: null }
  const year = Number(yearText)
  if (monthText === 'all') {
    return { startDate: `${yearText}-01-01`, endDate: `${yearText}-12-31` }
  }
  const month = Number(monthText)
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate()
  return {
    startDate: `${yearText}-${monthText}-01`,
    endDate: `${yearText}-${monthText}-${String(lastDay).padStart(2, '0')}`,
  }
}

function App() {
  const [module, setModule] = useState<ModuleId>('overview')
  const [year, setYear] = useState('all')
  const [month, setMonth] = useState('all')
  const [view, setView] = useState<ViewMode>('sankey')
  const [includeEstimated, setIncludeEstimated] = useState(true)
  const [dashboard, setDashboard] = useState<DashboardState>({ status: 'loading' })
  const [periodOptions, setPeriodOptions] = useState<PeriodOption[]>([])
  const [reloadKey, setReloadKey] = useState(0)
  const [demoMode, setDemoMode] = useState(false)
  const [appConfigError, setAppConfigError] = useState('')
  const [investmentPortfolio, setInvestmentPortfolio] = useState<InvestmentDataState<InvestmentPortfolio>>({ status: 'loading', requestKey: '' })
  const { privacyMode, togglePrivacyMode } = usePrivacyMode()
  const { startDate, endDate } = investmentDateBounds(year, month)
  const investmentRequestKey = `${year}:${month}:${startDate ?? 'all'}:${endDate ?? 'all'}:${reloadKey}`
  const period: PeriodId = year === 'all'
    ? 'all'
    : month === 'all' ? year as PeriodId : `${year}-${month}` as PeriodId
  const currentPortfolio = investmentPortfolio.requestKey === investmentRequestKey
    ? investmentPortfolio
    : null

  useEffect(() => {
    const controller = new AbortController()
    getAppConfig(controller.signal)
      .then((config) => {
        if (!controller.signal.aborted) {
          setDemoMode(config.demoMode)
          setAppConfigError('')
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setAppConfigError(error instanceof Error ? error.message : 'Could not read app configuration.')
        }
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()

    async function loadDashboard() {
      setDashboard({ status: 'loading' })
      try {
        const [summary, history, options] = await Promise.all([
          getWealthSummary(year, month, includeEstimated, controller.signal),
          getWealthHistory(year, month, includeEstimated, controller.signal),
          getPeriodOptions(controller.signal),
        ])
        if (!controller.signal.aborted) {
          setDashboard({ status: 'ready', summary, history })
          setPeriodOptions(options)
        }
      } catch (error) {
        if (controller.signal.aborted) return
        const message = error instanceof TypeError
          ? 'Could not connect to the API. Start the FastAPI backend and try again.'
          : error instanceof Error
            ? error.message
            : 'An unexpected error occurred while loading dashboard data.'
        setDashboard({ status: 'error', message })
      }
    }

    void loadDashboard()
    return () => controller.abort()
  }, [includeEstimated, month, reloadKey, year])

  useEffect(() => {
    if (dashboard.status !== 'ready' || view !== 'line' || currentPortfolio !== null) return

    const controller = new AbortController()
    getInvestmentPortfolio(startDate, endDate, 'all', controller.signal, year, month)
      .then((portfolio) => {
        if (!controller.signal.aborted) {
          setInvestmentPortfolio({ status: 'ready', value: portfolio, requestKey: investmentRequestKey })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setInvestmentPortfolio({
            status: 'error',
            message: error instanceof Error ? error.message : 'Could not load portfolio values.',
            requestKey: investmentRequestKey,
          })
        }
      })

    return () => controller.abort()
  }, [currentPortfolio, dashboard.status, endDate, investmentRequestKey, month, startDate, view, year])

  return (
    <div className={`app-shell${privacyMode ? ' privacy-mode' : ''}`}>
      <aside className="sidebar">
        <nav className="primary-nav" aria-label="Main navigation">
          {navigation.map((item) => (
            <button
              className={`nav-item${module === item.id ? ' active' : ''}`}
              key={item.label}
              type="button"
              aria-current={module === item.id ? 'page' : undefined}
              onClick={() => setModule(item.id)}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-tools">
          {demoMode && <span className="demo-mode-badge">Demo Mode</span>}
          {appConfigError && <span className="demo-mode-error" role="status" title={appConfigError}>Demo status unavailable</span>}
          <button
            type="button"
            className="privacy-mode-toggle"
            aria-pressed={privacyMode}
            aria-label={`Turn privacy mode ${privacyMode ? 'off' : 'on'}`}
            title="Toggle Privacy Mode (Shift+P)"
            onClick={togglePrivacyMode}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M2.5 12s3.4-6 9.5-6 9.5 6 9.5 6-3.4 6-9.5 6-9.5-6-9.5-6Z" />
              <circle cx="12" cy="12" r="2.5" />
              {privacyMode && <path d="M4 4 20 20" />}
            </svg>
            <span className="privacy-mode-label">Privacy Mode</span>
          </button>
        </div>
      </aside>

      <main className="main-content">
        {module === 'expenses' ? (
          <ExpenseTracker
            year={year}
            month={month}
            period={period}
            periodOptions={periodOptions}
            onYearChange={setYear}
            onMonthChange={setMonth}
            reloadKey={reloadKey}
            onDataChanged={() => setReloadKey((key) => key + 1)}
          />
        ) : module === 'income' ? (
          <IncomeTracker
            year={year}
            month={month}
            period={period}
            periodOptions={periodOptions}
            onYearChange={setYear}
            onMonthChange={setMonth}
            reloadKey={reloadKey}
            onDataChanged={() => setReloadKey((key) => key + 1)}
          />
        ) : module === 'investments' ? (
          <InvestmentTracker
            year={year}
            month={month}
            periodOptions={periodOptions}
            onYearChange={setYear}
            onMonthChange={setMonth}
            reloadKey={reloadKey}
            onDataChanged={() => setReloadKey((key) => key + 1)}
          />
        ) : module === 'taxes' ? (
          <TaxTracker
            year={year}
            month={month}
            period={period}
            periodOptions={periodOptions}
            onYearChange={setYear}
            onMonthChange={setMonth}
            reloadKey={reloadKey}
            onDataChanged={() => setReloadKey((key) => key + 1)}
          />
        ) : (
        <div className="dashboard">
          <header className="module-heading">
            <div>
              <p className="module-eyebrow">YOUR FINANCES</p>
              <h1>Overview</h1>
              <p className="module-description">See how income, spending, taxes, and investments come together.</p>
            </div>
          </header>
          <section className="flow-card">
            <div className="flow-card-header">
              <div className="flow-controls">
                <PeriodSelector
                  year={year}
                  month={month}
                  options={periodOptions}
                  onYearChange={setYear}
                  onMonthChange={setMonth}
                />
                <label className="estimate-toggle">
                  <input
                    type="checkbox"
                    checked={includeEstimated}
                    onChange={(event) => setIncludeEstimated(event.target.checked)}
                  />
                  <span>Include estimates</span>
                </label>
                <div className="view-switch" role="group" aria-label="Visualization style">
                  <button
                    type="button"
                    className={view === 'sankey' ? 'selected' : ''}
                    onClick={() => setView('sankey')}
                    aria-pressed={view === 'sankey'}
                  >
                    <span aria-hidden="true">⤳</span> Sankey
                  </button>
                  <button
                    type="button"
                    className={view === 'tank' ? 'selected' : ''}
                    onClick={() => setView('tank')}
                    aria-pressed={view === 'tank'}
                  >
                    <span aria-hidden="true">▥</span> Tank
                  </button>
                  <button
                    type="button"
                    className={view === 'line' ? 'selected' : ''}
                    onClick={() => setView('line')}
                    aria-pressed={view === 'line'}
                  >
                    <span aria-hidden="true">⌁</span> Line
                  </button>
                </div>
              </div>
            </div>

            {dashboard.status === 'ready' && (
              <OverviewKpiStrip summary={dashboard.summary} />
            )}

            <div className={`visualization-wrap visualization-wrap-${view}`}>
              {dashboard.status === 'loading' && (
                <p className="dashboard-message" role="status">Loading dashboard data…</p>
              )}
              {dashboard.status === 'error' && (
                <div className="dashboard-error" role="alert">
                  <p>Could not load dashboard data: {dashboard.message}</p>
                  <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Try again</button>
                </div>
              )}
              {dashboard.status === 'ready' && (
                (() => {
                  const portfolioError = currentPortfolio?.status === 'error'
                  const requiresPortfolio = view === 'line'
                  const isLoading = requiresPortfolio && (
                    currentPortfolio === null || currentPortfolio.status === 'loading'
                  )
                  const errors = [
                    requiresPortfolio && portfolioError && `Could not load portfolio values: ${currentPortfolio.message}`,
                  ].filter(Boolean)

                  if (isLoading) {
                    return <p className="dashboard-message" role="status">Loading investment data…</p>
                  }
                  if (errors.length > 0) {
                    return (
                      <div className="dashboard-error" role="alert">
                        <p>{errors.join(' ')}</p>
                        <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Try again</button>
                      </div>
                    )
                  }

                  return (
                    <FlowVisualization
                      summary={dashboard.summary}
                      history={dashboard.history}
                      portfolio={currentPortfolio?.status === 'ready' ? currentPortfolio.value : null}
                      view={view}
                      onNavigate={setModule}
                    />
                  )
                })()
              )}
            </div>

            <footer className="flow-card-footer">
              <span className="data-note"><span className="info-mark">i</span> Data from the Income, Expense, Tax, and Investment APIs.</span>
              {dashboard.status === 'ready' && dashboard.summary.includesEstimatedData && (
                <span className="estimated-note">Includes estimated income/tax data</span>
              )}
              {dashboard.status === 'ready' && dashboard.summary.investmentDataWarning && (
                <span className="investment-warning" role="status">{dashboard.summary.investmentDataWarning}</span>
              )}
            </footer>
          </section>
        </div>
        )}
      </main>
    </div>
  )
}

export default App
