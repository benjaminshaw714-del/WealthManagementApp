from __future__ import annotations

from datetime import date, date as DateType
from decimal import Decimal

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict
from pydantic import Field, field_validator, model_validator


class AppConfigRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demoMode: bool


class CategoryAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    amountCents: int


class WealthSummaryComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparisonLabel: str
    incomeDeltaPercent: float | None
    expenseDeltaPercent: float | None
    taxDeltaPercent: float | None
    wealthDeltaPercent: float | None
    savingsRateDeltaPoints: float | None
    effectiveTaxRateDeltaPoints: float | None


class WealthSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    income: list[CategoryAmount]
    expenses: list[CategoryAmount]
    taxes: list[CategoryAmount]
    investments: list[CategoryAmount]
    incomeCents: int
    expenseCents: int
    taxCents: int
    investmentCents: int
    investmentContributionsCents: int
    investmentWithdrawalsCents: int
    portfolioValueCents: int
    investmentGainLossCents: int
    retainedCents: int
    fundingGapCents: int
    wealthCents: int
    savingsRatePercent: float | None
    effectiveTaxRatePercent: float | None
    previousPeriodComparison: WealthSummaryComparison | None = None
    includesEstimatedData: bool
    investmentDataWarning: str | None = None


class WealthHistoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str
    label: str
    wealthCents: int


class PeriodOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    kind: Literal["all", "year_to_date", "year", "month"]


class ExpenseSubcategoryRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str


class ExpenseCategoryRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    subcategories: list[ExpenseSubcategoryRead]


class ExpenseCategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category name cannot be blank.")
        return normalized


class ExpenseSubcategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Subcategory name cannot be blank.")
        return normalized


class ExpenseCategoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category name cannot be blank.")
        return normalized


class ExpenseSubcategoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Subcategory name cannot be blank.")
        return normalized


class ExpenseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: DateType | None = None
    start_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    end_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    broad_category_id: int | None = Field(default=None, gt=0)
    subcategoryId: int = Field(
        validation_alias=AliasChoices("subcategoryId", "subcategory_id"),
        gt=0,
    )
    description: str = Field(min_length=1, max_length=1000)
    amountCents: int = Field(
        validation_alias=AliasChoices("amountCents", "amount_cents"),
        gt=0,
        le=2**63 - 1,
    )

    @field_validator("start_month", "end_month")
    @classmethod
    def month_must_be_calendar_valid(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(f"{value}-01")
        return value

    @field_validator("description")
    @classmethod
    def description_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Description cannot be blank.")
        return normalized

    @model_validator(mode="after")
    def validate_entry_mode(self) -> "ExpenseCreate":
        single_mode = self.date is not None and self.start_month is None and self.end_month is None
        spread_mode = self.date is None and self.start_month is not None and self.end_month is not None
        if not single_mode and not spread_mode:
            raise ValueError("Provide either date or both start_month and end_month.")
        if spread_mode and self.start_month > self.end_month:
            raise ValueError("start_month must be on or before end_month.")
        return self


class ExpenseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: DateType
    subcategoryId: int = Field(
        validation_alias=AliasChoices("subcategoryId", "subcategory_id"),
        gt=0,
    )
    broad_category_id: int | None = Field(default=None, gt=0)
    description: str = Field(min_length=1, max_length=1000)
    amountCents: int = Field(
        validation_alias=AliasChoices("amountCents", "amount_cents"),
        gt=0,
        le=2**63 - 1,
    )

    @field_validator("description")
    @classmethod
    def description_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Description cannot be blank.")
        return normalized

class ExpenseRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    date: DateType
    broadCategory: str
    subcategory: str
    description: str
    amountCents: int


class IncomeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: DateType | None = None
    start_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    end_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    category: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    is_estimated: bool = False
    replace_estimated: bool = False
    amountCents: int = Field(
        validation_alias=AliasChoices("amountCents", "amount_cents"),
        gt=0,
        le=2**63 - 1,
    )

    @field_validator("start_month", "end_month")
    @classmethod
    def month_must_be_calendar_valid(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(f"{value}-01")
        return value

    @field_validator("category")
    @classmethod
    def category_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def validate_entry_mode(self) -> "IncomeCreate":
        single_mode = self.date is not None and self.start_month is None and self.end_month is None
        spread_mode = self.date is None and self.start_month is not None and self.end_month is not None
        if not single_mode and not spread_mode:
            raise ValueError("Provide either date or both start_month and end_month.")
        if spread_mode and self.start_month > self.end_month:
            raise ValueError("start_month must be on or before end_month.")
        return self


class IncomeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: DateType
    category: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    amountCents: int = Field(
        validation_alias=AliasChoices("amountCents", "amount_cents"),
        gt=0,
        le=2**63 - 1,
    )
    is_estimated: bool = False

    @field_validator("category")
    @classmethod
    def category_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class IncomeRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    date: DateType
    category: str
    description: str | None
    amountCents: int
    is_estimated: bool


class TransactionCreateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: list[IncomeRead]
    replaced_count: int


class TaxCreate(IncomeCreate):
    pass


class TaxUpdate(IncomeUpdate):
    pass


class TaxRead(IncomeRead):
    pass


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_year: int = Field(ge=1, le=9998)
    target_year: int = Field(ge=1, le=9998)
    adjustment_percent: float = Field(default=0.0, allow_inf_nan=False)
    replace_existing_estimates: bool = True

    @model_validator(mode="after")
    def years_must_differ(self) -> "ForecastRequest":
        if self.source_year == self.target_year:
            raise ValueError("source_year and target_year must differ.")
        return self


class ForecastResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_count: int
    replaced_count: int


class ExpenseCsvImportRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    rowsImported: int
    categoriesCreated: int
    subcategoriesCreated: int


class InvestmentTransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    account: str = Field(min_length=1, max_length=160)
    action: str = Field(min_length=1, max_length=160)
    symbol: str | None = Field(default=None, max_length=40)
    description: str = Field(default="", max_length=2000)
    quantity: Decimal | None = Field(default=None, max_digits=20, decimal_places=8)
    price: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=8)
    feesCents: int | None = Field(default=None, ge=0, le=2**63 - 1)
    amountCents: int = Field(ge=-(2**63), le=2**63 - 1)

    @field_validator("account", "action")
    @classmethod
    def required_text_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be blank.")
        return normalized

    @field_validator("symbol", mode="before")
    @classmethod
    def blank_symbol_becomes_none(cls, value: str | None) -> str | None:
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        return value.strip()


class InvestmentTransactionRead(InvestmentTransactionCreate):
    id: int


class InvestmentCsvImportRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    rowsImported: int


class InvestmentOptionsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    periods: list[PeriodOption]
    accounts: list[str]
    latestDate: DateType | None


class InvestmentPortfolioHistoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: DateType
    valueCents: int


class InvestmentPortfolioHolding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    quantity: Decimal
    price: Decimal | None
    marketValueCents: int | None
    costBasisCents: int
    unrealizedGainLossCents: int | None
    marketCapCategory: str
    geographyCategory: str


class InvestmentPortfolioAllocationPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    marketValueCents: int
    percentOfPortfolio: float


class InvestmentPortfolioAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    marketValueCents: int
    percent: float
    positions: list[InvestmentPortfolioAllocationPosition]


class InvestmentPortfolioRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asOfDate: DateType
    currentValueCents: int
    totalGainLossCents: int
    totalCostBasisCents: int
    totalUnrealizedGainLossCents: int
    totalReturnPercent: float | None
    annualizedReturnPercent: float | None
    timeWeightedReturnPercent: float | None
    annualizedTimeWeightedReturnPercent: float | None
    benchmarkReturnPercent: float | None
    history: list[InvestmentPortfolioHistoryPoint]
    holdings: list[InvestmentPortfolioHolding]
    marketCapAllocation: list[InvestmentPortfolioAllocation]
    geographyAllocation: list[InvestmentPortfolioAllocation]
    unpricedSymbols: list[str]
