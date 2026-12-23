export type PeriodId = 'all' | 'ytd' | `${number}` | `${number}-${number}`

export type PeriodOption = {
  id: PeriodId
  label: string
  kind: 'all' | 'year_to_date' | 'year' | 'month'
}

export type CategoryAmount = {
  category: string
  amountCents: number
}

export type WealthSummaryComparison = {
  comparisonLabel: string
  incomeDeltaPercent: number | null
  expenseDeltaPercent: number | null
  taxDeltaPercent: number | null
  wealthDeltaPercent: number | null
  savingsRateDeltaPoints: number | null
  effectiveTaxRateDeltaPoints: number | null
}

export type DashboardSummary = {
  income: CategoryAmount[]
  expenses: CategoryAmount[]
  taxes: CategoryAmount[]
  investments: CategoryAmount[]
  incomeCents: number
  expenseCents: number
  taxCents: number
  investmentCents: number
  investmentContributionsCents: number
  investmentWithdrawalsCents: number
  portfolioValueCents: number
  investmentGainLossCents: number
  retainedCents: number
  fundingGapCents: number
  wealthCents: number
  savingsRatePercent: number | null
  effectiveTaxRatePercent: number | null
  previousPeriodComparison: WealthSummaryComparison | null
  includesEstimatedData: boolean
  investmentDataWarning: string | null
}

export type AppConfig = {
  demoMode: boolean
}

export type WealthHistoryPoint = {
  month: string
  label: string
  wealthCents: number
}

export type ExpenseCategory = {
  id: number
  name: string
  subcategories: { id: number; name: string }[]
}

export type ExpenseDraft = {
  date: string
  subcategoryId: number
  broad_category_id?: number
  description: string
  amountCents: number
}

export type ExpenseSpreadDraft = Omit<ExpenseDraft, 'date'> & {
  date?: never
  start_month: string
  end_month: string
}

export type ExpenseEntryDraft = ExpenseDraft | ExpenseSpreadDraft

export type ExpenseRecord = ExpenseDraft & {
  id: number
  broadCategory: string
  subcategory: string
}

export type ExpenseCsvImportResult = {
  filename: string
  rowsImported: number
  categoriesCreated: number
  subcategoriesCreated: number
}

export type ExpenseView = 'table' | 'dashboard'

export type IncomeRecord = {
  id: number
  date: string
  category: string
  description: string | null
  amountCents: number
  is_estimated: boolean
}

export type IncomeEntryDraft = {
  category: string
  description: string | null
  amountCents: number
  is_estimated: boolean
  replace_estimated: boolean
} & (
  | { date: string; start_month?: never; end_month?: never }
  | { date?: never; start_month: string; end_month: string }
)

export type IncomeUpdateDraft = Omit<IncomeRecord, 'id' | 'amountCents'> & {
  amountCents: number
}

export type TaxRecord = IncomeRecord
export type TaxEntryDraft = IncomeEntryDraft
export type TaxUpdateDraft = IncomeUpdateDraft

export type TransactionCreateResult<T> = {
  records: T[]
  replaced_count: number
}

export type ForecastRequest = {
  source_year: number
  target_year: number
  adjustment_percent: number
  replace_existing_estimates: boolean
}

export type ForecastResult = {
  created_count: number
  replaced_count: number
}

export type InvestmentTransaction = {
  id: number
  date: string
  account: string
  action: string
  symbol: string | null
  description: string
  quantity: number | null
  price: number | null
  feesCents: number | null
  amountCents: number
}

export type InvestmentTransactionDraft = Omit<InvestmentTransaction, 'id'>

export type InvestmentOptions = {
  periods: PeriodOption[]
  accounts: string[]
  latestDate: string | null
}

export type InvestmentPortfolio = {
  asOfDate: string
  currentValueCents: number
  totalGainLossCents: number
  totalCostBasisCents: number
  totalUnrealizedGainLossCents: number
  totalReturnPercent: number | null
  annualizedReturnPercent: number | null
  timeWeightedReturnPercent: number | null
  annualizedTimeWeightedReturnPercent: number | null
  benchmarkReturnPercent: number | null
  history: { date: string; valueCents: number }[]
  holdings: {
    symbol: string
    quantity: number
    price: number | null
    marketValueCents: number | null
    costBasisCents: number
    unrealizedGainLossCents: number | null
    marketCapCategory: string
    geographyCategory: string
  }[]
  marketCapAllocation: {
    category: string
    marketValueCents: number
    percent: number
    positions: {
      symbol: string
      marketValueCents: number
      percentOfPortfolio: number
    }[]
  }[]
  geographyAllocation: {
    category: string
    marketValueCents: number
    percent: number
    positions: {
      symbol: string
      marketValueCents: number
      percentOfPortfolio: number
    }[]
  }[]
  unpricedSymbols: string[]
}

export type InvestmentCsvImportResult = {
  filename: string
  rowsImported: number
}

export function formatCurrency(amountCents: number) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
  }).format(amountCents / 100)
}

export function formatExactCurrency(amountCents: number) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
  }).format(amountCents / 100)
}

export function sensitiveDisplayText(value: string, privacyMode: boolean) {
  return privacyMode ? '••••' : value
}
