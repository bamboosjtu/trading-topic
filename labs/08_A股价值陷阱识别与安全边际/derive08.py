"""从可见财务事实派生比率。派生以后才加入资金路径，绝不按盈亏反查入选名单。"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd
from base08 import SEVEN, bank_period, previous, universe

KEY = ["code", "signal"]


def divide(a, b):
    return a / b.where(b.gt(0))


def add_lines(*series):
    """只加总已经核对的列项，所有项目都缺失时不产生零值。"""
    return pd.concat(series, axis=1).sum(axis=1, min_count=1)


def trailing(current, annual, prior):
    return current + annual - prior


def price_signals():
    """用前一 Lab 已经发布的决策快照复算原安全边际。入口不读取持有结果。"""
    sys.path.insert(0, str(SEVEN))
    try:
        from portable07 import reprice

        inputs = universe()
        prices = reprice(inputs, previous("economic"))
    finally:
        sys.path.pop(0)
    table = pd.read_parquet(SEVEN / "data/analysis/screened.parquet", columns=KEY + ["entered", "cap"])
    x = prices.merge(table[table.entered][KEY + ["cap"]], on=KEY, how="left", validate="one_to_one")
    if not (x.cap.gt(500) & x.pb.gt(0) & x.margin.notna()).all():
        raise ValueError("市值门槛或定价异常")
    # 只保留市值区间，无需发布原日市值和报价。
    x["size_band"] = pd.cut(
        x.cap, [500, 1000, 2000, 5000, np.inf], labels=["500–1000", "1000–2000", "2000–5000", "5000以上"]
    ).astype(str)
    return (
        x[
            KEY
            + [
                "prior_label",
                "sector",
                "model",
                "report",
                "last_disclosure",
                "rate_date",
                "strict",
                "size_band",
                "margin",
                "pb",
                "recent",
                "normal",
                "dual_ttm",
                "dual_years",
                "高折现率",
                "低折现率",
            ]
        ]
        .sort_values(KEY)
        .reset_index(drop=True)
    )


def ratio_table(prices, ledger):
    keys = prices.set_index(KEY).index

    def period(tag):
        f = ledger[ledger.tag == tag].set_index(KEY)
        if f.index.duplicated().any() or len(f) != len(keys) or not keys.isin(f.index).all():
            raise ValueError(f"财报输入覆盖有误 {tag}")
        return f.loc[keys].reset_index(drop=True)

    x = prices.reset_index(drop=True).copy()
    q, p, z, y = [period(f"q{j}") for j in range(4)]
    fy, pre, old = [period(f"fy{j}") for j in range(1, 4)]
    if not x.report.eq(q.period).all():
        raise ValueError("最新报表期未对齐")

    def ttm(k, lag=0):
        a, b, c = [(q, fy, p), (p, pre, z), (z, old, y)][lag]
        return trailing(a[k], b[k], c[k])

    seen = ledger.groupby(KEY)["last"].max().reindex(keys).reset_index(drop=True)
    x["finance_asof"] = pd.concat([seen, x.last_disclosure], axis=1).max(axis=1)
    sales, prior_sales = ttm("sales"), ttm("sales", 1)
    profit, prior_profit = ttm("core"), ttm("core", 1)
    x["sales_growth"] = divide(sales, prior_sales) - 1
    x["asset_growth"] = divide(q.assets, p.assets) - 1
    x["core_growth"] = divide(profit, prior_profit) - 1
    x["core_margin"] = divide(profit, sales)
    x["margin_change"] = x.core_margin - divide(prior_profit, prior_sales)
    x["cash_margin"] = divide(ttm("ocf"), sales)
    x["cash_change"] = x.cash_margin - divide(ttm("ocf", 1), prior_sales)
    x["ar_change"] = divide(q.ar, sales) - divide(p.ar, prior_sales)
    x["inv_change"] = divide(q.inventory, sales) - divide(p.inventory, prior_sales)
    # 只有两期口径均有时才计入合同资产，不用准则变化制造应收增长。
    x["billed_change"] = divide(q.ar + q.contract, sales) - divide(p.ar + p.contract, prior_sales)
    x["goodwill_ratio"] = divide(q.goodwill, q.parent)
    x["other_ratio"] = divide(q.other_receivable, q.parent)
    x["other_change"] = x.other_ratio - divide(p.other_receivable, p.parent)
    now, was, earlier = ttm("impairment"), ttm("impairment", 1), ttm("impairment", 2)
    recent = divide(now, sales)
    prev = divide(was, prior_sales)
    older = divide(earlier, ttm("sales", 2))
    current_complete = recent.notna() & prev.notna()
    x["loss_burden"] = recent.where(current_complete, prev)
    x["burden_change"] = (recent - prev).where(current_complete, prev - older)
    x["impairment_end"] = q.period.where(current_complete, p.period).where(x.burden_change.notna())
    short = add_lines(q.short, q.current_due)
    gross = add_lines(short, q["long"], q.bonds)
    x["funds_to_short"] = q.currency / short.where(short > 0)
    x["short_gap"] = divide(short - q.currency, q.parent)
    x["net_debt"] = divide(gross - q.currency, q.parent)
    x["liability_ratio"] = divide(q.liab, q.assets)
    x["liability_change"] = x.liability_ratio - divide(p.liab, p.assets)
    received = add_lines(q.advance, q.presale)
    x["adj_liability"] = divide(q.liab - received, q.assets - received)
    fast = divide(ttm("operating_profit"), ttm("interest")) + 1
    slower = divide(ttm("operating_profit", 1), ttm("interest", 1)) + 1
    x["interest_cover"] = fast.combine_first(slower)
    x["interest_end"] = q.period.where(fast.notna(), p.period).where(x.interest_cover.notna())
    x["deposits_assets"] = divide(q.deposit, q.assets)
    x["deposit_change"] = x.deposits_assets - divide(p.deposit, p.assets)
    x["loan_deposit"] = divide(q.loans, q.deposit)
    x["funding_change"] = x.loan_deposit - divide(p.loans, p.deposit)
    x["asset_gap"] = x.asset_growth - x.sales_growth
    if not (x.finance_asof < x.signal).all():
        raise ValueError("财报取数存在前视")
    return x


def leave_one_out(frame, minimum=3):
    """逐期、同一历史行业内，剔除自身后取其他公司的中位数。"""
    result = frame.reset_index(drop=True).copy()
    cols = ["sales_growth", "asset_gap", "margin_change"]
    out = np.full((len(result), len(cols)), np.nan)
    count = np.zeros(len(result), int)
    for rows in result.groupby(["signal", "sector"], sort=True).indices.values():
        a = result.iloc[rows][cols].to_numpy(float)
        complete = np.isfinite(a).all(axis=1)
        for j, row in enumerate(rows):
            ok = complete.copy()
            ok[j] = False
            count[row] = int(ok.sum())
            if count[row] >= minimum:
                out[row] = np.median(a[ok], axis=0)
    result["peer_count"] = count
    for i, col in enumerate(cols):
        result["peer_" + col] = out[:, i]
    return result


def bank_join(frame, bank):
    out = frame.copy()
    cols = ["npl", "cover", "capital"]
    out["bank_end"] = out.signal.map(bank_period).where(out["model"].eq("银行"))
    for lag, suffix in [(0, ""), (1, "_prior")]:
        k = out[["code", "signal", "bank_end"]].copy()
        k["period"] = k.bank_end - pd.DateOffset(years=lag)
        rec = k.merge(
            bank[["code", "period", "released", *cols]],
            on=["code", "period"],
            how="left",
            validate="many_to_one",
        )
        usable = (rec.released < rec.signal) & (rec.released >= rec.period)
        for c in ["released", *cols]:
            out[c + suffix] = rec[c].where(usable)
    for c in cols:
        out[c + "_change"] = out[c] - out[c + "_prior"]
        out = out.drop(columns=[c + "_prior"])
    return out


def design(prices, ledger, monthly, bank):
    classified = leave_one_out(ratio_table(prices, ledger))
    base = bank_join(classified, bank)
    merged = base.merge(monthly, on=["signal", "sector"], how="left", validate="many_to_one")
    clocks = ["finance_asof", "rate_date", "released", "released_prior", "macro_asof"]
    merged["asof"] = merged[clocks].max(axis=1)
    if not (merged["asof"] < merged.signal).all() or merged.macro_asof.isna().any():
        raise ValueError("证据日历不完整或晚于信号")
    return merged.sort_values(["signal", "code"]).reset_index(drop=True)
