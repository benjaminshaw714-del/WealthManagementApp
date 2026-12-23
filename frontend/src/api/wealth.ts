import type {
  AppConfig,
  DashboardSummary,
  ExpenseCategory,
  ExpenseCsvImportResult,
  ExpenseDraft,
  ExpenseEntryDraft,
  ExpenseRecord,
  ForecastRequest,
  ForecastResult,
  IncomeEntryDraft,
  IncomeRecord,
  IncomeUpdateDraft,
  InvestmentCsvImportResult,
  InvestmentOptions,
  InvestmentPortfolio,
  InvestmentTransaction,
  InvestmentTransactionDraft,
  PeriodOption,
  TaxEntryDraft,
  TaxRecord,
  TaxUpdateDraft,
  TransactionCreateResult,
  WealthHistoryPoint,
} from '../types/finance'

async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = typeof body === 'object' && body !== null && 'detail' in body
      ? String(body.detail)
      : `${response.status} ${response.statusText}`
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

async function postJson<T>(path: string, payload: unknown): Promise<T> {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = typeof body === 'object' && body !== null && 'detail' in body
      ? String(body.detail)
      : `${response.status} ${response.statusText}`
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

async function updateJson<T>(path: string, method: 'PUT' | 'PATCH', payload: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = typeof body === 'object' && body !== null && 'detail' in body
      ? body.detail
      : `${response.status} ${response.statusText}`
    throw new Error(Array.isArray(detail) ? detail.join('\n') : String(detail))
  }
  return response.json() as Promise<T>
}

export function getAppConfig(signal: AbortSignal) {
  return getJson<AppConfig>('/api/app-config', signal)
}

export function getWealthSummary(year: string, month: string, includeEstimated: boolean, signal: AbortSignal) {
  const query = new URLSearchParams({ year, month, include_estimated: String(includeEstimated) })
  return getJson<DashboardSummary>(`/api/wealth-summary?${query}`, signal)
}

export function getWealthHistory(year: string, month: string, includeEstimated: boolean, signal: AbortSignal) {
  const query = new URLSearchParams({ year, month, include_estimated: String(includeEstimated) })
  return getJson<WealthHistoryPoint[]>(`/api/wealth-history?${query}`, signal)
}

export function getPeriodOptions(signal: AbortSignal) {
  return getJson<PeriodOption[]>('/api/period-options', signal)
}

export function getExpenseCategories(signal: AbortSignal) {
  return getJson<ExpenseCategory[]>('/api/expense-categories', signal)
}

export function createExpenseCategory(name: string) {
  return postJson<ExpenseCategory>('/api/expense-categories', { name })
}

export function createExpenseSubcategory(categoryId: number, name: string) {
  return postJson<ExpenseCategory['subcategories'][number]>(
    `/api/expense-categories/${categoryId}/subcategories`,
    { name },
  )
}

export function createExpense(expense: ExpenseEntryDraft) {
  return postJson<ExpenseRecord | ExpenseRecord[]>('/api/expenses', expense)
}

export function getExpenses(year: string, month: string, signal: AbortSignal) {
  const query = new URLSearchParams({ limit: '25000' })
  query.set('year', year)
  query.set('month', month)
  return getJson<ExpenseRecord[]>(`/api/expenses?${query}`, signal)
}

export function updateExpense(expenseId: number, expense: ExpenseDraft) {
  return updateJson<ExpenseRecord>(`/api/expenses/${expenseId}`, 'PUT', expense)
}

export function getIncomeCategories(signal: AbortSignal) {
  return getJson<string[]>('/api/income-categories', signal)
}

export function getIncomes(year: string, month: string, signal: AbortSignal) {
  const query = new URLSearchParams({ limit: '25000' })
  query.set('year', year)
  query.set('month', month)
  return getJson<IncomeRecord[]>(`/api/incomes?${query}`, signal)
}

export function createIncome(income: IncomeEntryDraft) {
  return postJson<TransactionCreateResult<IncomeRecord>>('/api/incomes', income)
}

export function updateIncome(incomeId: number, income: IncomeUpdateDraft) {
  return updateJson<IncomeRecord>(`/api/incomes/${incomeId}`, 'PUT', income)
}

export function forecastIncome(request: ForecastRequest) {
  return postJson<ForecastResult>('/api/incomes/forecast', request)
}

export function getTaxes(year: string, month: string, signal: AbortSignal) {
  const query = new URLSearchParams({ limit: '25000' })
  query.set('year', year)
  query.set('month', month)
  return getJson<TaxRecord[]>(`/api/taxes?${query}`, signal)
}

export function createTax(tax: TaxEntryDraft) {
  return postJson<TransactionCreateResult<TaxRecord>>('/api/taxes', tax)
}

export function getTaxCategories(signal: AbortSignal) {
  return getJson<string[]>('/api/tax-categories', signal)
}

export function updateTax(taxId: number, tax: TaxUpdateDraft) {
  return updateJson<TaxRecord>(`/api/taxes/${taxId}`, 'PUT', tax)
}

export function forecastTaxes(request: ForecastRequest) {
  return postJson<ForecastResult>('/api/taxes/forecast', request)
}

export function updateExpenseCategory(categoryId: number, name: string) {
  return updateJson<ExpenseCategory>(`/api/expense-categories/${categoryId}`, 'PATCH', { name })
}

export function updateExpenseSubcategory(subcategoryId: number, name: string) {
  return updateJson<ExpenseCategory['subcategories'][number]>(
    `/api/expense-subcategories/${subcategoryId}`,
    'PATCH',
    { name },
  )
}

export function getInvestmentOptions(signal: AbortSignal) {
  return getJson<InvestmentOptions>('/api/investment-options', signal)
}

export function getInvestmentTransactions(
  startDate: string | null,
  endDate: string | null,
  account: string,
  signal: AbortSignal,
  year?: string,
  month?: string,
) {
  const query = new URLSearchParams({ limit: '25000' })
  if (startDate) query.set('start_date', startDate)
  if (endDate) query.set('end_date', endDate)
  if (account !== 'all') query.set('account', account)
  if (year) query.set('year', year)
  if (month) query.set('month', month)
  return getJson<InvestmentTransaction[]>(`/api/investments?${query}`, signal)
}

export function getInvestmentPortfolio(
  startDate: string | null,
  endDate: string | null,
  account: string,
  signal: AbortSignal,
  year?: string,
  month?: string,
) {
  const query = new URLSearchParams()
  if (startDate) query.set('start_date', startDate)
  if (endDate) query.set('end_date', endDate)
  if (account !== 'all') query.set('account', account)
  if (year) query.set('year', year)
  if (month) query.set('month', month)
  return getJson<InvestmentPortfolio>(`/api/investment-portfolio?${query}`, signal)
}

export function createInvestmentTransaction(transaction: InvestmentTransactionDraft) {
  return postJson<InvestmentTransaction>('/api/investments', transaction)
}

export async function uploadInvestmentCsv(file: File): Promise<InvestmentCsvImportResult> {
  const formData = new FormData()
  formData.append('file', file)
  const response = await fetch('/api/investments/import', {
    method: 'POST',
    body: formData,
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = typeof body === 'object' && body !== null && 'detail' in body
      ? body.detail
      : `${response.status} ${response.statusText}`
    throw new Error(Array.isArray(detail) ? detail.join('\n') : String(detail))
  }
  return response.json() as Promise<InvestmentCsvImportResult>
}

export async function uploadExpenseCsv(file: File): Promise<ExpenseCsvImportResult> {
  const formData = new FormData()
  formData.append('file', file)
  const response = await fetch('/api/expenses/import', {
    method: 'POST',
    body: formData,
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = typeof body === 'object' && body !== null && 'detail' in body
      ? body.detail
      : `${response.status} ${response.statusText}`
    throw new Error(Array.isArray(detail) ? detail.join('\n') : String(detail))
  }
  return response.json() as Promise<ExpenseCsvImportResult>
}
