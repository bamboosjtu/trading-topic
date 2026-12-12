"""Lab 1 的完整月度窗口、逆回购现金流和逐基准配对。"""

import numpy as np
import pandas as pd

from bank_backtest import simulate_bank_dca, xirr


def _first_target(end, years, buy_day):
    if years <= 0 or not 1 <= buy_day <= 28:
        raise ValueError("期限须为正，买入日须为 1 至 28")
    month = end.to_period("M") - (years * 12 - 1)
    return month.start_time + pd.Timedelta(days=buy_day - 1)


def run_rolling_windows(
    *, symbol, name, prices, dividends, listing_date, end_dates, horizon_years,
    monthly_amount=5000., buy_day=1, lot_size=100, dividend_reinvest=True,
):
    rows = []
    listing = pd.Timestamp(listing_date)
    prices = prices.copy()
    prices["date"] = pd.to_datetime(prices["date"])
    for end in pd.DatetimeIndex(end_dates):
        if listing > end:
            continue
        start = _first_target(end, horizon_years, buy_day)
        window = prices.loc[prices["date"].between(start, end)]
        if window.empty or window["date"].max() < listing:
            continue
        summary = simulate_bank_dca(
            symbol=symbol, name=name, prices=window, dividends=dividends,
            listing_date=listing, as_of_date=end.date().isoformat(), window_start=start,
            horizon_years=horizon_years, monthly_amount=monthly_amount, buy_day=buy_day,
            lot_size=lot_size, dividend_reinvest=dividend_reinvest,
        ).summary
        rows.append({
            "symbol": symbol, "name": name, "end_date": end, "horizon_years": horizon_years,
            "start_date": summary["start_date"], "xirr": summary["xirr"],
            "total_return": summary["total_return"], "full_horizon": summary["full_horizon"],
            "contribution_months": summary["contribution_months"],
        })
    return pd.DataFrame(rows)


def _schedule(calendar, start, end, buy_day):
    dates = calendar[(calendar >= start) & (calendar <= end)]
    eligible = dates[dates.day >= buy_day]
    return dates, eligible[~eligible.to_period("M").duplicated()]


def index_closes(frame, code):
    """核对全收益代码，不能以丢掉 H 前缀的价格指数代替。"""
    if frame.empty or frame["指数代码"].isna().any() or not frame["指数代码"].eq(code).all():
        raise ValueError(f"{code} 缺少匹配的全收益指数行情")
    dates = pd.to_datetime(frame["日期"], errors="coerce")
    close = pd.to_numeric(frame["收盘"], errors="coerce")
    if dates.isna().any() or dates.duplicated().any() or not np.isfinite(close).all() or close.le(0).any():
        raise ValueError(f"{code} 的日期或指数点位无效")
    return pd.DataFrame({"date": dates, "symbol": code, "close": close,
                         "source": "AKShare-中证指数"}).sort_values("date")


def compute_index_rolling_xirr(
    *, symbol, name, prices, sessions, end_dates, horizon_years, monthly_amount=5000., buy_day=1,
):
    """模拟按全收益指数点位买入理论份额，保留相同月度投入和估值日。"""
    if prices.empty or not prices["symbol"].eq(symbol).all():
        raise ValueError(f"全收益指数缓存与 {symbol} 不符")
    level = prices.set_index("date")["close"].astype(float)
    if not level.index.is_unique or not np.isfinite(level).all() or level.le(0).any():
        raise ValueError(f"{symbol} 指数缓存异常")
    calendar = pd.DatetimeIndex(sessions).unique().sort_values()
    rows = []
    for end in pd.DatetimeIndex(end_dates):
        start = _first_target(end, horizon_years, buy_day)
        dates, deposits = _schedule(calendar, start, end, buy_day)
        complete = (len(deposits) == horizon_years * 12 and dates[-1] == end
                    and dates.isin(level.index).all())
        value = rate = np.nan
        if complete:
            value = float((monthly_amount / level.loc[deposits]).sum() * level.loc[end])
            rate = xirr([-monthly_amount] * len(deposits) + [value], [*deposits, end])
        rows.append({
            "symbol": symbol, "name": name, "horizon_years": horizon_years,
            "start_date": start, "end_date": end, "full_horizon": complete,
            "contribution_months": len(deposits) if complete else 0, "xirr": rate,
            "total_return": value / (monthly_amount * len(deposits)) - 1 if complete else np.nan,
        })
    return pd.DataFrame(rows)


def compute_repo_rolling_xirr(
    *, repo_rates, end_dates, horizon_years, sessions, monthly_amount=5000., buy_day=1,
):
    """以独立开市日为基准，前一交易日定盘利率按自然日间隔计息。"""
    rates = repo_rates.copy()
    rates["date"] = pd.to_datetime(rates["date"])
    rates = rates.set_index("date")["rate_pct"].astype(float)
    if not rates.index.is_unique or rates.index.hasnans:
        raise ValueError("逆回购定盘利率日期重复或无效")
    calendar = pd.DatetimeIndex(sessions).unique().sort_values()
    rows = []
    for end in pd.DatetimeIndex(end_dates):
        start = _first_target(end, horizon_years, buy_day)
        dates, deposits = _schedule(calendar, start, end, buy_day)
        window = rates.reindex(dates)
        count = len(deposits)
        complete = (
            count == horizon_years * 12 and dates[-1] == end
            and np.isfinite(window).all()
        )
        row = {
            "symbol": "GC001", "name": "国债逆回购", "start_date": start, "end_date": end,
            "horizon_years": horizon_years, "full_horizon": bool(complete),
            "contribution_months": count if complete else 0,
            "xirr": np.nan, "total_return": np.nan,
        }
        if complete:
            # 账户入金和 XIRR 负现金流由同一份逐日投入表生成，缺月不补投。
            flows = pd.Series(monthly_amount, index=deposits).reindex(dates, fill_value=0.)
            days = dates.to_series().diff().dt.days
            growth = 1 + window.shift(1) * days / 36500
            growth.iloc[0] = 1.
            cash = 0.
            for factor, deposit in zip(growth, flows):
                cash = cash * factor + deposit
            row["total_return"] = cash / flows.sum() - 1
            row["xirr"] = xirr([-flows.loc[d] for d in deposits] + [cash], [*deposits, end])
        rows.append(row)
    return pd.DataFrame(rows)


def _valid_windows(frame):
    if frame.empty:
        return pd.DataFrame(columns=["end_date", "xirr"])
    valid = frame.loc[frame["full_horizon"].eq(True) & np.isfinite(frame["xirr"])].copy()
    if "contribution_months" in valid:
        valid = valid.loc[valid["contribution_months"].eq(valid["horizon_years"] * 12)]
    if "start_date" in valid:
        first = pd.to_datetime(valid["start_date"]).dt.to_period("M")
        last = pd.to_datetime(valid["end_date"]).dt.to_period("M")
        valid = valid.loc[first == last - (valid["horizon_years"] * 12 - 1)]
    if valid["end_date"].duplicated().any():
        raise ValueError("同期限重复的滚动窗口结束日")
    return valid[["end_date", "xirr"]]


def compute_rolling_winrates(rolling_results, benchmark_results, *, min_comparable_windows=12):
    """每个期限按统一月末一对一配对，各基准独立检验有效分母。"""
    if rolling_results.empty:
        return pd.DataFrame()
    rows = []
    for (symbol, name, years), group in rolling_results.groupby(["symbol", "name", "horizon_years"]):
        bank = _valid_windows(group)
        row = {
            "symbol": symbol, "name": name, "horizon_years": int(years),
            "window_count": len(group), "comparable_windows": len(bank),
            "xirr_positive_rate": (
                bank["xirr"].gt(0).mean() if len(bank) >= min_comparable_windows else np.nan
            ),
        }
        for code, metric in (("GC001", "beat_repo"), ("H00300", "beat_csi300"),
                             ("H00905", "beat_csi500")):
            frame = benchmark_results.get(code)
            row[f"{metric}_windows"] = 0
            row[f"{metric}_rate"] = np.nan
            if frame is None or frame.empty:
                continue
            benchmark = _valid_windows(frame.loc[frame["horizon_years"].eq(years)])
            if bank.empty or benchmark.empty:
                continue
            matched = bank.merge(benchmark, on="end_date", validate="one_to_one",
                                 suffixes=("_bank", "_benchmark"))
            row[f"{metric}_windows"] = len(matched)
            if len(matched) >= min_comparable_windows:
                row[f"{metric}_rate"] = matched["xirr_bank"].gt(matched["xirr_benchmark"]).mean()
        rows.append(row)
    return pd.DataFrame(rows)
