"""Lab 1 的单标的纯计算，供单只、并排和滚动实验使用。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np
import pandas as pd


def normalize_symbol(value: Any) -> str:
    digits = "".join(c for c in str(value) if c.isdigit())
    return digits[-6:].zfill(6)


def build_total_return_history(
    prices: pd.DataFrame,
    dividends: pd.DataFrame,
) -> pd.DataFrame:
    """用不复权收盘价和每股现金分红构建标的总收益净值。"""
    frame = prices[["date", "close"]].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.dropna().drop_duplicates("date", keep="last").sort_values("date")
    events = dividends[["ex_date", "cash_dividend_per_share"]].copy()
    events["ex_date"] = pd.to_datetime(events["ex_date"])
    events = events.groupby("ex_date", as_index=False)["cash_dividend_per_share"].sum()
    frame = frame.merge(events, left_on="date", right_on="ex_date", how="left")
    frame["cash_dividend_per_share"] = frame["cash_dividend_per_share"].fillna(0.0)
    frame["daily_total_return"] = (
        (frame["close"] + frame["cash_dividend_per_share"])
        / frame["close"].shift(1)
        - 1.0
    )
    frame.loc[frame.index[0], "daily_total_return"] = 0.0
    frame["total_return_nav"] = (1.0 + frame["daily_total_return"]).cumprod()
    frame["drawdown"] = (
        frame["total_return_nav"] / frame["total_return_nav"].cummax() - 1.0
    )
    return frame[
        [
            "date", "close", "cash_dividend_per_share", "daily_total_return",
            "total_return_nav", "drawdown",
        ]
    ]


def xirr(cashflows: Iterable[float], dates: Iterable[Any]) -> float:
    values = np.asarray(list(cashflows), dtype=float)
    timestamps = [pd.Timestamp(date) for date in dates]
    if len(values) != len(timestamps) or len(values) < 2:
        return np.nan
    if len(set(timestamps)) < 2 or not np.isfinite(values).all():
        return np.nan
    if np.all(values >= 0) or np.all(values <= 0):
        return np.nan
    if values.sum() == 0:
        return 0.0
    years = np.array(
        [(date - timestamps[0]).total_seconds() / (365.25 * 86400)
         for date in timestamps],
        dtype=float,
    )

    def npv(rate: float) -> float:
        return float(np.sum(values / np.power(1.0 + rate, years)))

    lower = -0.9999
    upper = 1.0
    lower_value = npv(lower)
    upper_value = npv(upper)
    while lower_value * upper_value > 0 and upper < 1_000_000:
        upper = upper * 2.0 + 1.0
        upper_value = npv(upper)
    if lower_value * upper_value > 0:
        return np.nan
    for _ in range(250):
        midpoint = (lower + upper) / 2.0
        midpoint_value = npv(midpoint)
        if abs(midpoint_value) < 1e-8:
            return float(midpoint)
        if lower_value * midpoint_value <= 0:
            upper = midpoint
        else:
            lower = midpoint
            lower_value = midpoint_value
    return float((lower + upper) / 2.0)


def contribution_dates(
    trading_dates: Iterable[Any],
    *,
    start_date: Any,
    end_date: Any,
    buy_day: int = 1,
) -> list[pd.Timestamp]:
    dates = pd.DatetimeIndex(pd.to_datetime(list(trading_dates))).sort_values().unique()
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    dates = dates[(dates >= start) & (dates <= end)]
    if len(dates) == 0:
        return []

    selected: list[pd.Timestamp] = [pd.Timestamp(dates[0])]
    first_period = pd.Timestamp(dates[0]).to_period("M")
    last_period = pd.Timestamp(dates[-1]).to_period("M")
    for period in pd.period_range(first_period + 1, last_period, freq="M"):
        target = period.start_time + pd.Timedelta(days=buy_day - 1)
        candidates = dates[
            (dates.to_period("M") == period) & (dates >= target)
        ]
        if len(candidates):
            selected.append(pd.Timestamp(candidates[0]))
    return selected


def _shares_on_or_before(
    snapshots: dict[pd.Timestamp, int],
    date: pd.Timestamp,
) -> int:
    eligible = [key for key in snapshots if key <= date]
    return snapshots[max(eligible)] if eligible else 0


def _max_loss_duration_days(account_history: pd.DataFrame) -> int:
    """账户资产低于累计投入的最长连续天数。"""
    if account_history.empty:
        return 0
    asset = account_history["account_asset"].astype(float).reset_index(drop=True)
    contribution = account_history["cumulative_contribution"].astype(float).reset_index(drop=True)
    underwater = (asset < contribution).fillna(False)
    if not underwater.any():
        return 0
    max_run = 0
    current_run = 0
    for flag in underwater:
        if flag:
            current_run += 1
            if current_run > max_run:
                max_run = current_run
        else:
            current_run = 0
    return int(max_run)


def _strategy_max_drawdown(account_history: pd.DataFrame) -> float:
    """现金流调整后策略净值回撤：剔除新增本金的影响。"""
    if account_history.empty:
        return np.nan
    # 月度资金按收盘价投入，只有当天新增的外部现金流需要从收盘资产中扣除。
    assets = account_history["account_asset"].astype(float)
    invested = account_history["cumulative_contribution"].astype(float)
    if not np.isfinite(assets).all() or not np.isfinite(invested).all():
        raise ValueError("策略回撤需要有限的资产和投入")
    if (assets.iloc[:-1] <= 0).any() or (assets < 0).any():
        raise ValueError("策略回撤的期初资产必须为正，期末资产不能为负")
    growth = (assets - invested.diff()) / assets.shift(1)
    growth.iloc[0] = 1.0
    nav = growth.cumprod()
    return float((nav / nav.cummax() - 1.0).min())


@dataclass
class BacktestOutput:
    summary: dict[str, Any]
    transactions: pd.DataFrame
    account_history: pd.DataFrame
    total_return_history: pd.DataFrame


def simulate_bank_dca(
    *,
    symbol: str,
    name: str,
    prices: pd.DataFrame,
    dividends: pd.DataFrame,
    listing_date: Any,
    as_of_date: str,
    horizon_years: int,
    expected_end_date: Any = None,
    window_start: Any = None,
    monthly_amount: float = 5000.0,
    buy_day: int = 1,
    lot_size: int = 100,
    dividend_reinvest: bool = True,
) -> BacktestOutput:
    """单只银行月度定投回测。

    纯计算函数：输入不复权行情 + 已实施分红 DataFrame，输出交易流水、
    账户历史、标的总收益净值与汇总指标。不调用任何外部接口。

    回测口径（与本 Lab .md 一致）：
    - 每月投入固定金额，不足 1 手的零钱留现金；
    - 除权日按收盘价立即用分红再投资原标的；
    - 不计算手续费与分红税；
    - 上市晚于窗口起点或数据不完整时，比较指标返回 np.nan。
    """
    symbol = normalize_symbol(symbol)
    as_of = pd.Timestamp(as_of_date)
    requested_start = (
        pd.Timestamp(window_start) if window_start is not None
        else as_of - pd.DateOffset(years=horizon_years)
    )
    listing = pd.Timestamp(listing_date)

    price = prices.copy()
    price["date"] = pd.to_datetime(price["date"])
    price = price[
        price["date"].le(as_of) & price["date"].ge(min(requested_start, listing))
    ].drop_duplicates("date", keep="last").sort_values("date")
    if price.empty:
        raise ValueError(f"{symbol} 在 {horizon_years} 年窗口内无行情")

    actual_start_target = max(requested_start, listing)
    available = price[price["date"].ge(actual_start_target)]
    if available.empty:
        raise ValueError(f"{symbol} 上市后至截止日无行情")
    start = pd.Timestamp(available["date"].iloc[0])
    end = pd.Timestamp(price["date"].max())
    price = price[price["date"].between(start, end)].reset_index(drop=True)
    full_horizon = bool(
        end == (pd.Timestamp(expected_end_date) if expected_end_date is not None else as_of)
        and listing <= requested_start
        and start <= requested_start + pd.Timedelta(days=15)
    )

    schedule = set(
        contribution_dates(
            price["date"],
            start_date=start,
            end_date=end,
            buy_day=buy_day,
        )
    )
    if window_start is not None:
        full_horizon = full_horizon and len(schedule) == horizon_years * 12
    dividend_events = dividends.copy()
    if dividend_events.empty:
        dividend_events = pd.DataFrame(
            columns=["record_date", "ex_date", "cash_dividend_per_share"]
        )
    dividend_events["record_date"] = pd.to_datetime(
        dividend_events["record_date"], errors="coerce"
    )
    dividend_events["ex_date"] = pd.to_datetime(
        dividend_events["ex_date"], errors="coerce"
    )
    dividend_events = dividend_events[
        dividend_events["ex_date"].between(start, end)
    ].copy()
    grouped_dividends = {
        date: group for date, group in dividend_events.groupby("ex_date")
    }

    cash = 0.0
    shares = 0
    cumulative_contribution = 0.0
    total_dividend = 0.0
    total_purchase_cost = 0.0
    snapshots: dict[pd.Timestamp, int] = {}
    transactions: list[dict[str, Any]] = []
    account_rows: list[dict[str, Any]] = []
    external_cashflows: list[float] = []
    external_dates: list[pd.Timestamp] = []

    def execute_buy(date: pd.Timestamp, close: float, trade_type: str) -> None:
        nonlocal cash, shares, total_purchase_cost
        buy_shares = int(cash // (close * lot_size)) * lot_size
        buy_amount = buy_shares * close
        cash -= buy_amount
        shares += buy_shares
        total_purchase_cost += buy_amount
        transactions.append(
            {
                "symbol": symbol,
                "name": name,
                "horizon": f"{horizon_years}Y",
                "date": date,
                "trade_type": trade_type,
                "buy_price": close,
                "buy_shares": buy_shares,
                "buy_amount": buy_amount,
                "fee": 0.0,
                "remaining_cash": cash,
                "cumulative_shares": shares,
                "cumulative_contribution": cumulative_contribution,
                "repo_interest_accrued": 0.0,
                "dividend_received": 0.0,
                "dividend_tax": 0.0,
            }
        )

    for row in price.itertuples(index=False):
        date = pd.Timestamp(row.date)
        close = float(row.close)
        dividend_received_today = 0.0

        if date in grouped_dividends:
            for event in grouped_dividends[date].itertuples(index=False):
                record_date = (
                    pd.Timestamp(event.record_date)
                    if pd.notna(event.record_date)
                    else date - pd.Timedelta(days=1)
                )
                eligible_shares = _shares_on_or_before(snapshots, record_date)
                dividend_cash = (
                    eligible_shares * float(event.cash_dividend_per_share)
                )
                cash += dividend_cash
                total_dividend += dividend_cash
                dividend_received_today += dividend_cash
            if dividend_reinvest and dividend_received_today > 0:
                execute_buy(date, close, "dividend_reinvest")
                transactions[-1]["dividend_received"] = dividend_received_today

        if date in schedule:
            cash += monthly_amount
            cumulative_contribution += monthly_amount
            external_cashflows.append(-monthly_amount)
            external_dates.append(date)
            execute_buy(date, close, "monthly_contribution")

        snapshots[date] = shares
        market_value = shares * close
        asset = market_value + cash
        account_profit_rate = (
            asset / cumulative_contribution - 1.0
            if cumulative_contribution > 0 else np.nan
        )
        account_rows.append(
            {
                "symbol": symbol,
                "name": name,
                "horizon": f"{horizon_years}Y",
                "date": date,
                "close": close,
                "shares": shares,
                "cash": cash,
                "market_value": market_value,
                "account_asset": asset,
                "cumulative_contribution": cumulative_contribution,
                "account_profit_rate": account_profit_rate,
                "dividend_received": dividend_received_today,
            }
        )

    account = pd.DataFrame(account_rows)
    transaction_frame = pd.DataFrame(transactions)
    ending_market_value = float(account["market_value"].iloc[-1])
    ending_asset = float(account["account_asset"].iloc[-1])
    ending_cash = float(account["cash"].iloc[-1])
    ending_shares = int(account["shares"].iloc[-1])
    external_cashflows.append(ending_asset)
    external_dates.append(end)
    annualized_return = xirr(external_cashflows, external_dates)

    total_history = build_total_return_history(price, dividend_events)
    volatility = float(
        total_history["daily_total_return"].iloc[1:].std(ddof=1) * math.sqrt(252)
    )
    average_buy_price = (
        total_purchase_cost / ending_shares if ending_shares else np.nan
    )
    current_profit_rate = (
        float(price["close"].iloc[-1]) / average_buy_price - 1.0
        if average_buy_price and not np.isnan(average_buy_price) else np.nan
    )
    total_return = (
        ending_asset / cumulative_contribution - 1.0
        if cumulative_contribution else np.nan
    )
    max_loss = float(account["account_profit_rate"].min())
    max_drawdown = float(total_history["drawdown"].min())
    max_loss_duration = _max_loss_duration_days(account)
    strategy_max_dd = _strategy_max_drawdown(account)

    summary = {
        "symbol": symbol,
        "name": name,
        "horizon": f"{horizon_years}Y",
        "requested_start_date": requested_start,
        "start_date": start,
        "end_date": end,
        "listing_date": listing,
        "full_horizon": full_horizon,
        "contribution_months": len(schedule),
        "total_contribution": cumulative_contribution,
        "ending_shares": ending_shares,
        "ending_cash": ending_cash,
        "ending_market_value": ending_market_value,
        "ending_asset": ending_asset,
        "total_dividend": total_dividend,
        "total_return": total_return if full_horizon else np.nan,
        "xirr": annualized_return if full_horizon else np.nan,
        "average_buy_price": average_buy_price if full_horizon else np.nan,
        "current_profit_rate": current_profit_rate if full_horizon else np.nan,
        "max_drawdown": max_drawdown if full_horizon else np.nan,
        "max_loss_vs_contribution": max_loss if full_horizon else np.nan,
        "strategy_max_drawdown": strategy_max_dd if full_horizon else np.nan,
        "max_loss_duration_days": max_loss_duration if full_horizon else np.nan,
        "volatility": volatility if full_horizon else np.nan,
        "dividend_reinvest": dividend_reinvest,
    }
    return BacktestOutput(
        summary=summary,
        transactions=transaction_frame,
        account_history=account,
        total_return_history=total_history.assign(
            symbol=symbol, name=name, horizon=f"{horizon_years}Y"
        ),
    )
