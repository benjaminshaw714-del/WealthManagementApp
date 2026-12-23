from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
import logging
from math import isfinite, prod
from threading import Lock
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import InvestmentTransaction
from .schemas import (
    InvestmentPortfolioAllocation,
    InvestmentPortfolioAllocationPosition,
    InvestmentPortfolioHistoryPoint,
    InvestmentPortfolioHolding,
    InvestmentPortfolioRead,
)


@dataclass(frozen=True)
class PriceBar:
    date: date
    close: float
    split_ratio: float = 0


PriceLoader = Callable[[set[str], date, date], dict[str, list[PriceBar]]]
MetadataLoader = Callable[[set[str]], dict[str, dict[str, object]]]

_LOGGER = logging.getLogger(__name__)
_BENCHMARK_SYMBOL = "^SP500TR"
_FALLBACK_BENCHMARK_SYMBOL = "^GSPC"
_TICKER_ALIASES = {
    "BRKB": "BRK-B",
    "BRK.B": "BRK-B",
    "BF.B": "BF-B",
}

# Keep fund-specific overrides here when Yahoo Finance fund metadata is incomplete.
FALLBACK_ALLOCATION: dict[str, tuple[str, str]] = {
    "VT": ("Broad/Blended", "Global / Blended"),
    "VTI": ("Broad/Blended", "Domestic / US"),
    "VXUS": ("Broad/Blended", "International"),
    "VTSAX": ("Broad/Blended", "Domestic / US"),
    "VITSX": ("Broad/Blended", "Domestic / US"),
    "VTSNX": ("Broad/Blended", "International"),
    "VTIAX": ("Broad/Blended", "International"),
    "VEMPX": ("Broad/Blended", "Domestic / US"),
    "VIEIX": ("Broad/Blended", "Domestic / US"),
    "FZROX": ("Broad/Blended", "Domestic / US"),
    "FSKAX": ("Broad/Blended", "Domestic / US"),
    "FSPSX": ("Broad/Blended", "International"),
    "VFIAX": ("Large Cap", "Domestic / US"),
    "VIIIX": ("Large Cap", "Domestic / US"),
    "VINIX": ("Large Cap", "Domestic / US"),
    "FXAIX": ("Large Cap", "Domestic / US"),
    "VIMAX": ("Mid Cap", "Domestic / US"),
    "VMCIX": ("Mid Cap", "Domestic / US"),
    "FSMDX": ("Mid Cap", "Domestic / US"),
    "VSMAX": ("Small Cap", "Domestic / US"),
    "VSIIX": ("Small Cap", "Domestic / US"),
    "FSSNX": ("Small Cap", "Domestic / US"),
    "FIPFX": ("Broad/Blended", "Global / Blended"),
    "FDEWX": ("Broad/Blended", "Global / Blended"),
    "VTIVX": ("Broad/Blended", "Global / Blended"),
    "VFFVX": ("Broad/Blended", "Global / Blended"),
}
_METADATA_CACHE: dict[str, dict[str, object]] = {}
_METADATA_CACHE_LOCK = Lock()

class PriceLookupError(RuntimeError):
    pass


def normalize_yahoo_ticker(symbol: str) -> str:
    normalized = symbol.strip().upper()
    return _TICKER_ALIASES.get(normalized, normalized.replace(".", "-"))


def _load_yahoo_prices(symbols: set[str], start_date: date, end_date: date) -> dict[str, list[PriceBar]]:
    try:
        import yfinance as yf
    except ImportError as error:
        raise PriceLookupError("Install the backend requirements to enable Yahoo Finance prices.") from error

    def load_symbol(symbol: str) -> tuple[str, list[PriceBar]]:
        try:
            history = yf.Ticker(symbol).history(
                start=start_date.isoformat(),
                end=(end_date + timedelta(days=1)).isoformat(),
                auto_adjust=False,
                actions=True,
                timeout=20,
            )
        except Exception as error:
            raise PriceLookupError(f"{symbol}: {error}") from error
        bars: list[PriceBar] = []
        for timestamp, row in history.iterrows():
            close = float(row["Close"])
            if not isfinite(close) or close <= 0:
                continue
            split_ratio = float(row.get("Stock Splits", 0) or 0)
            bars.append(PriceBar(timestamp.date(), close, split_ratio))
        return symbol, bars

    with ThreadPoolExecutor(max_workers=min(5, len(symbols))) as executor:
        return dict(executor.map(load_symbol, sorted(symbols)))


def _load_yahoo_metadata(symbols: set[str]) -> dict[str, dict[str, object]]:
    try:
        import yfinance as yf
    except ImportError as error:
        raise PriceLookupError("Install the backend requirements to enable Yahoo Finance metadata.") from error

    normalized_symbols = {normalize_yahoo_ticker(symbol) for symbol in symbols}
    with _METADATA_CACHE_LOCK:
        missing = normalized_symbols - _METADATA_CACHE.keys()
    if not missing:
        with _METADATA_CACHE_LOCK:
            return {symbol: dict(_METADATA_CACHE[symbol]) for symbol in normalized_symbols}

    def load_symbol(symbol: str) -> tuple[str, dict[str, object]]:
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.info or {}
            metadata = {
                key: info.get(key)
                for key in ("marketCap", "category", "country", "region")
                if info.get(key) is not None
            }
            try:
                fund_profile = ticker.funds_data.fund_profile
            except Exception as error:
                _LOGGER.debug("Yahoo Finance fund profile unavailable for %s: %s", symbol, error)
                fund_profile = {}
            if isinstance(fund_profile, dict):
                metadata.setdefault("category", fund_profile.get("categoryName"))
                metadata.setdefault("country", fund_profile.get("country"))
                metadata.setdefault("region", fund_profile.get("region"))
            return symbol, metadata
        except Exception as error:
            _LOGGER.warning("Yahoo Finance metadata unavailable for %s: %s", symbol, error)
            return symbol, {}

    with ThreadPoolExecutor(max_workers=min(5, len(missing))) as executor:
        loaded = dict(executor.map(load_symbol, sorted(missing)))
    with _METADATA_CACHE_LOCK:
        _METADATA_CACHE.update(loaded)
        return {symbol: dict(_METADATA_CACHE[symbol]) for symbol in normalized_symbols}


def _allocation_categories(
    symbol: str,
    metadata: dict[str, object],
) -> tuple[str, str]:
    fallback = FALLBACK_ALLOCATION.get(normalize_yahoo_ticker(symbol))
    if fallback is not None:
        return fallback

    category = str(metadata.get("category") or "").casefold()
    market_cap_value = metadata.get("marketCap")
    try:
        market_cap = float(market_cap_value) if market_cap_value is not None else None
    except (TypeError, ValueError):
        market_cap = None

    if any(word in category for word in ("small", "micro")):
        market_cap_category = "Small Cap"
    elif "mid" in category:
        market_cap_category = "Mid Cap"
    elif "large" in category:
        market_cap_category = "Large Cap"
    elif any(word in category for word in ("blend", "total market", "broad market")):
        market_cap_category = "Broad/Blended"
    elif market_cap is not None and market_cap >= 10_000_000_000:
        market_cap_category = "Large Cap"
    elif market_cap is not None and market_cap >= 2_000_000_000:
        market_cap_category = "Mid Cap"
    elif market_cap is not None and market_cap > 0:
        market_cap_category = "Small Cap"
    else:
        market_cap_category = "Other/Unclassified"

    country = str(metadata.get("country") or "").casefold()
    region = str(metadata.get("region") or "").casefold()
    geography_text = f"{category} {region}"
    if any(word in geography_text for word in ("global", "world", "international", "emerging", "foreign")):
        geography_category = (
            "Global / Blended"
            if any(word in geography_text for word in ("global", "world"))
            else "International"
        )
    elif country in {"united states", "united states of america", "usa", "us"} or region in {"us", "usa"}:
        geography_category = "Domestic / US"
    elif country:
        geography_category = "International"
    else:
        geography_category = "Other/Unclassified"
    return market_cap_category, geography_category


def _allocation_summary(
    holdings: list[InvestmentPortfolioHolding],
    attribute: str,
    categories: tuple[str, ...],
) -> list[InvestmentPortfolioAllocation]:
    amounts = {category: 0 for category in categories}
    positions: dict[str, list[InvestmentPortfolioAllocationPosition]] = {
        category: [] for category in categories
    }
    total = sum(
        holding.marketValueCents
        for holding in holdings
        if holding.marketValueCents is not None and holding.marketValueCents > 0
    )
    for holding in holdings:
        category = getattr(holding, attribute)
        if (
            holding.marketValueCents is not None
            and holding.marketValueCents > 0
            and category in amounts
        ):
            amounts[category] += holding.marketValueCents
            positions[category].append(
                InvestmentPortfolioAllocationPosition(
                    symbol=holding.symbol,
                    marketValueCents=holding.marketValueCents,
                    percentOfPortfolio=holding.marketValueCents / total * 100 if total else 0,
                )
            )
    return [
        InvestmentPortfolioAllocation(
            category=category,
            marketValueCents=amounts[category],
            percent=amounts[category] / total * 100 if total else 0,
            positions=sorted(
                positions[category],
                key=lambda position: (-position.marketValueCents, position.symbol),
            ),
        )
        for category in categories
    ]


def _period_points(start_date: date, end_date: date) -> list[date]:
    day_count = (end_date - start_date).days
    if day_count <= 45:
        return [start_date + timedelta(days=offset) for offset in range(day_count + 1)]
    point = date(start_date.year, start_date.month, 1)
    points: list[date] = []
    while point <= end_date:
        next_month = date(point.year + (1 if point.month == 12 else 0), point.month % 12 + 1, 1)
        month_end = next_month - timedelta(days=1)
        points.append(min(month_end, end_date))
        point = next_month
    return points


def _xirr(cash_flows: list[tuple[date, float]]) -> float | None:
    flows_by_date: dict[date, float] = {}
    for flow_date, amount in cash_flows:
        flows_by_date[flow_date] = flows_by_date.get(flow_date, 0) + amount
    flows = sorted((day, amount) for day, amount in flows_by_date.items() if amount)
    if not flows or not any(amount < 0 for _, amount in flows) or not any(amount > 0 for _, amount in flows):
        return None

    first_date = flows[0][0]
    years = [(day - first_date).days / 365.25 for day, _ in flows]

    def npv(rate: float) -> float:
        return sum(amount / (1 + rate) ** year for (_, amount), year in zip(flows, years))

    low, high = -0.9999, 1000.0
    low_value, high_value = npv(low), npv(high)
    if low_value * high_value > 0:
        return None
    for _ in range(120):
        middle = (low + high) / 2
        middle_value = npv(middle)
        if abs(middle_value) < 0.01:
            return middle * 100
        if (middle_value > 0) == (low_value > 0):
            low, low_value = middle, middle_value
        else:
            high = middle
    result = (low + high) / 2
    return result * 100 if isfinite(result) else None


def _time_weighted_return(
    period_start: date,
    period_end: date,
    opening_value_cents: int,
    portfolio_value: Callable[[date, bool], int],
    external_flow_dates: set[date],
    return_cash_flows: dict[date, int],
) -> tuple[float | None, float | None]:
    if period_end <= period_start:
        return None, None

    subperiod_start: date | None = None
    subperiod_start_value = 0
    if opening_value_cents > 0:
        subperiod_start_value = portfolio_value(period_start, True)
        if subperiod_start_value > 0:
            subperiod_start = period_start

    growth_factor = 1.0
    valid_subperiods = 0
    active_start: date | None = None
    active_end: date | None = None

    def chain_subperiod(end_date: date, end_value: int) -> None:
        nonlocal growth_factor, valid_subperiods, active_start, active_end
        if subperiod_start is None or subperiod_start_value <= 0:
            return
        return_amount = sum(
            amount
            for flow_date, amount in return_cash_flows.items()
            if subperiod_start < flow_date <= end_date
        )
        growth_factor *= (end_value + return_amount) / subperiod_start_value
        valid_subperiods += 1
        if active_start is None:
            active_start = subperiod_start
        active_end = end_date

    for flow_date in sorted(
        day for day in external_flow_dates
        if period_start <= day <= period_end
    ):
        if subperiod_start is None:
            value_after_flow = portfolio_value(flow_date, True)
            if value_after_flow > 0:
                subperiod_start = flow_date
                subperiod_start_value = value_after_flow
            continue
        if flow_date <= subperiod_start:
            continue

        chain_subperiod(flow_date, portfolio_value(flow_date, False))
        value_after_flow = portfolio_value(flow_date, True)
        if value_after_flow > 0:
            subperiod_start = flow_date
            subperiod_start_value = value_after_flow
        else:
            subperiod_start = None
            subperiod_start_value = 0

    if subperiod_start is not None and subperiod_start < period_end:
        chain_subperiod(period_end, portfolio_value(period_end, True))

    if valid_subperiods == 0:
        return None, None

    time_weighted_return = (growth_factor - 1) * 100
    active_days = (active_end - active_start).days if active_start and active_end else 0
    annualized_return = (
        (growth_factor ** (365.25 / active_days) - 1) * 100
        if active_days >= 365 and growth_factor >= 0
        else None
    )
    return time_weighted_return, annualized_return


def get_investment_portfolio(
    session: Session,
    start_date: date | None,
    end_date: date | None,
    account: str | None,
    price_loader: PriceLoader = _load_yahoo_prices,
    year: str | None = None,
    month: str | None = None,
    benchmark_price_loader: PriceLoader | None = None,
    metadata_loader: MetadataLoader = _load_yahoo_metadata,
) -> InvestmentPortfolioRead:
    comparison_month = month if year == "all" and month not in (None, "all") else None
    if year not in (None, "all") and start_date is None:
        start_date = date(int(year), int(month) if month not in (None, "all") else 1, 1)
        if month not in (None, "all"):
            next_month = date(
                start_date.year + (start_date.month == 12),
                start_date.month % 12 + 1,
                1,
            )
            end_date = next_month - timedelta(days=1)
        else:
            end_date = date(start_date.year, 12, 31)
    if comparison_month and start_date is None:
        latest_transaction_date = session.scalar(
            select(InvestmentTransaction.transaction_date)
            .order_by(InvestmentTransaction.transaction_date.desc())
            .limit(1)
        )
        if latest_transaction_date is not None:
            month_number = int(comparison_month)
            comparison_year = latest_transaction_date.year
            if month_number > latest_transaction_date.month:
                comparison_year -= 1
            month_end = date(
                comparison_year + (month_number == 12),
                month_number % 12 + 1,
                1,
            ) - timedelta(days=1)
            end_date = min(month_end, date.today())

    as_of = end_date or date.today()
    statement = (
        select(InvestmentTransaction)
        .where(InvestmentTransaction.transaction_date <= as_of)
        .order_by(InvestmentTransaction.transaction_date, InvestmentTransaction.id)
    )
    if account is not None:
        statement = statement.where(InvestmentTransaction.account == account)
    transactions = list(session.scalars(statement).all())
    earliest_transaction = next(
        (transaction.transaction_date for transaction in transactions if transaction.symbol),
        as_of,
    )
    price_start = min(earliest_transaction, start_date) if start_date else earliest_transaction
    symbols = {
        normalize_yahoo_ticker(transaction.symbol)
        for transaction in transactions
        if transaction.symbol and transaction.quantity is not None
        and transaction.quantity != 0
        and transaction.action.strip().casefold()
        in {"buy", "drip_buy", "sell", "transfer", "security transfer"}
    }
    prices = price_loader(symbols, price_start, as_of) if symbols else {}
    normalized_prices: dict[str, list[PriceBar]] = {
        symbol.upper(): sorted(bars, key=lambda bar: bar.date)
        for symbol, bars in prices.items()
    }
    unpriced = sorted(symbol for symbol in symbols if not normalized_prices.get(symbol))
    splits_after: dict[str, list[tuple[date, float]]] = {}
    for symbol, bars in normalized_prices.items():
        splits_after[symbol] = [
            (bar.date, bar.split_ratio) for bar in bars if bar.split_ratio > 0
        ]

    share_transactions: list[tuple[InvestmentTransaction, str, float]] = []
    for transaction in transactions:
        if not transaction.symbol or transaction.quantity is None:
            continue
        symbol = normalize_yahoo_ticker(transaction.symbol)
        action = transaction.action.strip().casefold()
        quantity = float(transaction.quantity)
        if action in {"buy", "drip_buy"}:
            quantity = abs(quantity)
        elif action == "sell":
            quantity = -abs(quantity)
        elif action not in {"transfer", "security transfer"}:
            continue
        split_adjustment = prod(
            ratio for split_date, ratio in splits_after.get(symbol, [])
            if split_date > transaction.transaction_date
        )
        share_transactions.append((transaction, symbol, quantity * split_adjustment))

    def prices_as_of(day: date) -> dict[str, float]:
        result: dict[str, float] = {}
        for symbol, bars in normalized_prices.items():
            for bar in reversed(bars):
                if bar.date <= day:
                    result[symbol] = bar.close
                    break
        return result

    def value_as_of(
        day: date,
        include_transactions_on_day: bool = True,
    ) -> tuple[int, dict[str, float]]:
        quantities: dict[str, float] = {}
        for transaction, symbol, quantity in share_transactions:
            if (
                transaction.transaction_date < day
                or (include_transactions_on_day and transaction.transaction_date == day)
            ):
                quantities[symbol] = quantities.get(symbol, 0) + quantity
        closing_prices = prices_as_of(day)
        values = {
            symbol: quantity * closing_prices[symbol]
            for symbol, quantity in quantities.items()
            if abs(quantity) > 1e-8 and symbol in closing_prices
        }
        return round(sum(values.values()) * 100), values

    if start_date is None:
        history_start = earliest_transaction
    else:
        history_start = start_date
    chart_dates = _period_points(history_start, as_of) if history_start <= as_of else []
    history = [
        InvestmentPortfolioHistoryPoint(date=day, valueCents=value_as_of(day)[0])
        for day in chart_dates
    ]
    if comparison_month:
        points_by_year: dict[int, InvestmentPortfolioHistoryPoint] = {}
        for point in history:
            if point.date.month == int(comparison_month):
                points_by_year[point.date.year] = point
        history = [points_by_year[year] for year in sorted(points_by_year)]
    current_value, current_values = value_as_of(as_of)

    cost_basis_by_symbol: dict[str, int] = {}
    quantity_by_symbol: dict[str, float] = {}
    basis_by_symbol: dict[str, float] = {}
    for transaction, symbol, quantity in share_transactions:
        if transaction.transaction_date > as_of:
            continue
        action = transaction.action.strip().casefold()
        current_quantity = quantity_by_symbol.get(symbol, 0)
        current_basis = basis_by_symbol.get(symbol, 0)
        if action in {"buy", "drip_buy"}:
            purchase_quantity = max(quantity, 0)
            if purchase_quantity <= 0:
                continue
            purchase_basis = abs(transaction.amount_cents)
            if purchase_basis == 0 and transaction.price is not None:
                purchase_basis = round(
                    purchase_quantity * float(transaction.price) * 100
                    + (transaction.fees_cents or 0)
                )
            quantity_by_symbol[symbol] = current_quantity + purchase_quantity
            basis_by_symbol[symbol] = current_basis + purchase_basis
        elif action == "sell":
            sold_quantity = abs(quantity)
            average_cost = current_basis / current_quantity if current_quantity > 0 else 0
            basis_by_symbol[symbol] = max(0, current_basis - round(average_cost * sold_quantity))
            quantity_by_symbol[symbol] = current_quantity - sold_quantity
        elif action in {"transfer", "security transfer"}:
            if quantity < 0:
                transferred_out = abs(quantity)
                average_cost = current_basis / current_quantity if current_quantity > 0 else 0
                basis_by_symbol[symbol] = max(
                    0,
                    current_basis - round(average_cost * transferred_out),
                )
                quantity_by_symbol[symbol] = current_quantity - transferred_out
            elif quantity > 0:
                transfer_basis = abs(transaction.amount_cents)
                if transfer_basis == 0 and transaction.price is not None:
                    transfer_basis = round(quantity * float(transaction.price) * 100)
                quantity_by_symbol[symbol] = current_quantity + quantity
                basis_by_symbol[symbol] = current_basis + transfer_basis

    cost_basis_by_symbol = {
        symbol: round(basis)
        for symbol, basis in basis_by_symbol.items()
    }

    period_transactions = [
        transaction for transaction in transactions
        if (start_date is None or transaction.transaction_date >= start_date)
        and transaction.transaction_date <= as_of
    ]
    if start_date is None:
        opening_value = 0
        first_flow_date = earliest_transaction
    else:
        opening_value = value_as_of(start_date - timedelta(days=1))[0]
        first_flow_date = start_date

    transaction_flows: list[tuple[date, float]] = []
    dividend_cash_flow_cents = 0
    for transaction in period_transactions:
        action = transaction.action.strip().casefold()
        if action in {"transfer", "security transfer"}:
            continue
        if action in {"buy", "drip_buy", "sell"}:
            symbol = normalize_yahoo_ticker(transaction.symbol or "")
            if not transaction.symbol or not normalized_prices.get(symbol):
                continue
            amount_cents = transaction.amount_cents
        elif action in {"cash_income_dividend", "drip_dividend"}:
            amount_cents = transaction.amount_cents
            dividend_cash_flow_cents += amount_cents
        elif action == "fee_tax":
            amount_cents = -abs(transaction.amount_cents)
        else:
            continue
        amount = amount_cents / 100
        transaction_flows.append((transaction.transaction_date, amount))
    period_cash_flow_cents = round(sum(amount * 100 for _, amount in transaction_flows))
    cash_flows = list(transaction_flows)
    if opening_value:
        cash_flows.append((first_flow_date, -opening_value))
    cash_flows.append((as_of, current_value / 100))

    total_gain_loss = current_value - opening_value + period_cash_flow_cents
    net_invested = opening_value - period_cash_flow_cents + dividend_cash_flow_cents
    total_return = total_gain_loss / net_invested * 100 if net_invested > 0 else None
    annualized_return = _xirr(cash_flows)
    time_weighted_start = (
        date(as_of.year, int(comparison_month), 1)
        if comparison_month
        else history_start
    )
    time_weighted_opening_value = (
        value_as_of(time_weighted_start - timedelta(days=1))[0]
        if comparison_month
        else opening_value
    )
    external_flow_dates = {
        transaction.transaction_date
        for transaction, symbol, quantity in share_transactions
        if transaction.transaction_date >= time_weighted_start
        and transaction.transaction_date <= as_of
        and abs(quantity) > 1e-8
        and symbol in normalized_prices
        and transaction.action.strip().casefold()
        in {"buy", "sell", "transfer", "security transfer"}
    }
    return_cash_flows: dict[date, int] = {}
    for transaction in period_transactions:
        if transaction.transaction_date < time_weighted_start:
            continue
        action = transaction.action.strip().casefold()
        if action == "cash_income_dividend":
            amount_cents = transaction.amount_cents
        elif action == "fee_tax":
            amount_cents = -abs(transaction.amount_cents)
        else:
            continue
        return_cash_flows[transaction.transaction_date] = (
            return_cash_flows.get(transaction.transaction_date, 0) + amount_cents
        )
    time_weighted_return, annualized_time_weighted_return = _time_weighted_return(
        time_weighted_start,
        as_of,
        time_weighted_opening_value,
        lambda day, include_day_flows: value_as_of(day, include_day_flows)[0],
        external_flow_dates,
        return_cash_flows,
    )

    current_prices = prices_as_of(as_of)
    benchmark_start = history_start
    if comparison_month:
        benchmark_start = date(as_of.year, int(comparison_month), 1)
    benchmark_loader = benchmark_price_loader or _load_yahoo_prices
    benchmark_fetch_start = benchmark_start - timedelta(days=14)
    try:
        benchmark_bars = benchmark_loader(
            {_BENCHMARK_SYMBOL},
            benchmark_fetch_start,
            as_of,
        ).get(_BENCHMARK_SYMBOL, [])
    except RuntimeError as error:
        _LOGGER.warning("Yahoo Finance total-return benchmark unavailable: %s", error)
        benchmark_bars = []
    if not benchmark_bars:
        try:
            benchmark_bars = benchmark_loader(
                {_FALLBACK_BENCHMARK_SYMBOL},
                benchmark_fetch_start,
                as_of,
            ).get(_FALLBACK_BENCHMARK_SYMBOL, [])
        except RuntimeError as error:
            _LOGGER.warning("Yahoo Finance price-return benchmark fallback unavailable: %s", error)
            benchmark_bars = []
    ordered_benchmark_bars = sorted(benchmark_bars, key=lambda item: item.date)
    starting_benchmark_bar = next(
        (bar for bar in reversed(ordered_benchmark_bars) if bar.date < benchmark_start),
        None,
    )
    if starting_benchmark_bar is None:
        starting_benchmark_bar = next(
            (bar for bar in ordered_benchmark_bars
             if benchmark_start <= bar.date <= as_of),
            None,
        )
    ending_benchmark_bar = next(
        (bar for bar in reversed(ordered_benchmark_bars)
         if bar.date <= as_of),
        None,
    )
    benchmark_return = (
        (ending_benchmark_bar.close / starting_benchmark_bar.close - 1) * 100
        if starting_benchmark_bar and ending_benchmark_bar
        else None
    )

    metadata_symbols = {
        symbol for symbol, quantity in quantity_by_symbol.items()
        if abs(quantity) > 1e-8
        if symbol not in FALLBACK_ALLOCATION
    }
    metadata = metadata_loader(metadata_symbols) if metadata_symbols else {}
    classifications = {
        symbol: _allocation_categories(symbol, metadata.get(symbol, {}))
        for symbol, quantity in quantity_by_symbol.items()
        if abs(quantity) > 1e-8
    }
    holdings = [
        InvestmentPortfolioHolding(
            symbol=symbol,
            quantity=round(quantity, 8),
            price=current_prices.get(symbol),
            marketValueCents=round(current_values[symbol] * 100)
            if symbol in current_values else None,
            costBasisCents=cost_basis_by_symbol.get(symbol, 0),
            unrealizedGainLossCents=round(current_values[symbol] * 100)
            - cost_basis_by_symbol.get(symbol, 0)
            if symbol in current_values else None,
            marketCapCategory=classifications[symbol][0],
            geographyCategory=classifications[symbol][1],
        )
        for symbol, quantity in sorted(quantity_by_symbol.items())
        if abs(quantity) > 1e-8
    ]
    market_cap_categories = (
        "Large Cap",
        "Mid Cap",
        "Small Cap",
        "Broad/Blended",
        "Other/Unclassified",
    )
    geography_categories = (
        "Domestic / US",
        "International",
        "Global / Blended",
        "Other/Unclassified",
    )
    total_cost_basis = sum(cost_basis_by_symbol.values())
    total_unrealized_gain_loss = sum(
        holding.unrealizedGainLossCents
        for holding in holdings
        if holding.unrealizedGainLossCents is not None
    )
    return InvestmentPortfolioRead(
        asOfDate=as_of,
        currentValueCents=current_value,
        totalGainLossCents=total_gain_loss,
        totalCostBasisCents=total_cost_basis,
        totalUnrealizedGainLossCents=total_unrealized_gain_loss,
        totalReturnPercent=total_return,
        annualizedReturnPercent=annualized_return,
        timeWeightedReturnPercent=time_weighted_return,
        annualizedTimeWeightedReturnPercent=annualized_time_weighted_return,
        benchmarkReturnPercent=benchmark_return,
        history=history,
        holdings=holdings,
        marketCapAllocation=_allocation_summary(
            holdings,
            "marketCapCategory",
            market_cap_categories,
        ),
        geographyAllocation=_allocation_summary(
            holdings,
            "geographyCategory",
            geography_categories,
        ),
        unpricedSymbols=unpriced,
    )
