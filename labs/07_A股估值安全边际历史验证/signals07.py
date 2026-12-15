"""单期估值。输入只有该期合资格证券与当时披露的记录，不接收未来收益。"""

from __future__ import annotations

import math
from collections import Counter

import numpy as np
import pandas as pd
from residual07 import OTHER_YIELD, ROUTES, Business, value

NA = float("nan")


def ttm(current, annual, prior):
    return current + annual - prior


def fiscal_period(day):
    """信号日只选约定报告期，不因晚披露而回看当前季度实际结果。"""
    if day.month not in (5, 9, 11):
        raise ValueError("没有定义该月的财报窗口")
    return pd.Timestamp(day.year, {5: 3, 9: 6, 11: 9}[day.month], 1) + pd.offsets.MonthEnd(0)


def spread(x, y):
    if not (math.isfinite(x) and math.isfinite(y)) or y <= 0:
        return NA
    return x / y - 1


def clean_return(report):
    """复制原模型的扣非 ROE 代理和异常分母保护。"""
    roe, earn, core, sales = (report[k].amount for k in ("roe", "income", "core", "sales"))
    if not all(math.isfinite(x) for x in (roe, earn, core, sales)):
        return NA
    if sales <= 0 or abs(earn) <= 0.0001 * sales or roe * earn <= 0:
        return NA
    return 0.01 * roe * core / earn


def working(row):
    sales = row["sales"].amount
    a, b, c = (row[k].amount for k in ("ar", "inventory", "advance"))
    return (a + b - c) / sales if sales > 0 else NA


def finite_or_zero(x):
    return x if math.isfinite(x) else 0.0


def input_row(ticker, day, sector, shares, price, store, rate, delta, book_shares):
    """book_shares 按报告期末确定，事项公告必须在 day 之前。"""
    q = fiscal_period(day)
    prev = q - pd.DateOffset(years=1)
    fy = [pd.Timestamp(day.year - n, 12, 31) for n in range(1, 6)]
    labels = [q, prev] + fy
    records = {k: store.point(ticker, k, day) for k in labels}
    current, prior = records[q], records[prev]

    def trailing(key):
        return ttm(current[key].amount, records[fy[0]][key].amount, prior[key].amount)

    def audited(r, keys):
        return all(r[k].quality in ("一致", "均未单列") for k in keys)

    shown = [obs.published for r in records.values() for obs in r.values() if pd.notna(obs.published)]
    if shown and max(shown) >= day:
        raise ValueError("信息不属于信号日可见集合")
    ann = [records[k] for k in fy]
    hist = [clean_return(r) for r in ann]
    valid = [r for r in hist if math.isfinite(r)]
    dual = sum(math.isfinite(h) and audited(r, ["core", "roe"]) for r, h in zip(ann, hist))
    years = len(valid)
    dual_ttm = all(audited(records[k], ["core"]) for k in (q, prev, fy[0]))
    known = max(shown) if shown else pd.NaT
    metric = {
        "code": ticker,
        "signal": day,
        "sector": sector,
        "price": price,
        "shares": shares,
        "report": q,
        "last_disclosure": known,
        "n": years,
        "dual_years": dual,
        "dual_ttm": dual_ttm,
        "available_versions": len(shown),
        "rf": rate,
    }
    flags = Counter(a.quality for r in records.values() for a in r.values())
    metric.update(conflicts=flags["重大分歧"] + flags["分歧"], single=flags["单源"])
    if sector not in ROUTES:
        return dict(**metric, reason="历史行业缺失")
    route = ROUTES[sector]
    name = route.model
    metric["model"] = name
    ordinary = current["parent"].amount - current["other"].amount
    bps = current["bps"].amount
    equity_check = spread(bps * book_shares, ordinary)
    change = spread(shares, book_shares)
    usable_bps = audited(current, ["bps"])
    direct = audited(current, ["parent", "other"])
    source = "归母减其他权益"
    if (
        not math.isfinite(ordinary)
        and current["parent"].quality == "缺失"
        and usable_bps
        and bps > 0
        and book_shares > 0
        and name not in ("银行", "非银")
    ):
        ordinary = book_shares * bps
        source = "双源每股净资产"
    dual_book = direct or (abs(equity_check) <= 0.01 and usable_bps) or source == "双源每股净资产"
    metric.update(
        share_change=change,
        book_check=equity_check,
        dual_book=dual_book,
        equity_source=source,
        book=ordinary / shares,
        pb=price * shares / ordinary if ordinary > 0 else NA,
    )
    if not (math.isfinite(ordinary) and ordinary > 0):
        return dict(**metric, reason="普通股权益不足")
    if not math.isfinite(change) or abs(change) > 0.01:
        return dict(**metric, reason="季末后股数变化")
    if (
        not dual_book or not math.isfinite(equity_check) or abs(equity_check) > 0.01
    ) and source != "双源每股净资产":
        return dict(**metric, reason="权益核对未通过")
    sales, profit, core, cash = (trailing(k) for k in ("sales", "income", "core", "ocf"))
    other = finite_or_zero(current["other"].amount)
    latest = (core - other * OTHER_YIELD) / ordinary
    if not all(math.isfinite(x) for x in (sales, profit, core, latest)) or sales <= 0:
        return dict(**metric, reason="滚动三期不全或分歧")
    metric.update(pe=price * shares / (core - other * OTHER_YIELD) if latest > 0 else NA)
    if years < 3:
        return dict(**metric, reason="年报不足三期")
    middle = float(np.median(valid))
    dispersion = float(np.subtract(*np.quantile(valid, [0.75, 0.25])))
    losses = sum(i <= 0 for i in valid)
    if middle <= 0 or (years - losses) < 2 or latest < -0.35:
        return dict(**metric, reason="盈利基础不足")
    loan = current["loans"].amount / ordinary if name == "银行" else 0.0
    if not math.isfinite(loan) or (name == "银行" and loan <= 0):
        return dict(**metric, reason="银行贷款未核实")
    is_financial = name in ("银行", "非银")
    borrowed = turn_pressure = slip = NA
    weak = False
    if not is_financial:
        borrowed = (current["short"].amount + current["long"].amount - current["currency"].amount) / ordinary
        turn_pressure = working(current) - working(prior)
        past_cash = [
            r["ocf"].amount / r["sales"].amount
            for r in ann[:3]
            if r["sales"].amount > 0 and math.isfinite(r["ocf"].amount)
        ]
        if past_cash:
            slip = cash / sales - float(np.median(past_cash))
        gap = [r["ocf"].amount - r["capex"].amount for r in ann[:3]]
        weak = all(map(math.isfinite, gap)) and sum(x < 0 for x in gap) >= 2
    b = Business(
        ordinary / shares,
        middle,
        latest,
        dispersion,
        sales / ordinary,
        loan,
        finite_or_zero(turn_pressure),
        finite_or_zero(slip),
        weak,
        finite_or_zero(borrowed),
        route,
    )
    result, _ = value(b, delta, rate)
    matched = dual_book and dual_ttm and dual >= 3
    status = "修复" if latest <= 0 or losses >= 2 else "常态"
    tied = all(audited(records[k], ["core", "income", "sales"]) for k in (q, prev, fy[0]))
    metric.update(
        reference=result["value"],
        cost=result["cost"],
        status=status,
        strict=matched,
        extra_strict=bool(matched and tied),
        normal=middle,
        recent=latest,
        iqr=dispersion,
        turnover=b.turnover,
        loan=loan,
        working=turn_pressure,
        slip=slip,
        weak=weak,
        borrowing=borrowed,
        margin=1 - price / result["value"],
        first_roe=result["first_roe"],
        discount=rate,
        reason="通过",
    )
    return metric


def as_business(row):
    return Business(
        row.book,
        row.normal,
        row.recent,
        row.iqr,
        row.turnover,
        row.loan,
        finite_or_zero(row.working),
        finite_or_zero(row.slip),
        bool(row.weak),
        finite_or_zero(row.borrowing),
        ROUTES[row.sector],
    )


def contextual_rates(bonds, signal):
    """十年期国债用信号日前最近一个有效报价，避免盘后时间的含糊。"""
    prior = bonds.dropna(subset=["EMM00166466"]).copy()
    prior["day"] = pd.to_datetime(prior.SOLAR_DATE)
    row = prior[prior.day < signal].sort_values("day").iloc[-1]
    if (signal - row.day).days > 10 or not 0.5 < row.EMM00166466 < 9:
        raise ValueError("无风险利率过旧或单位异常")
    return row.day, float(row.EMM00166466) / 100


def generate(eligible, store, macros, bonds, shares):
    """输入证券已在当日通过市场门槛。当期以后的交易数据不送入计算。"""
    ordered = shares[shares.code.isin(eligible.code.unique())].sort_values("end")
    out = []
    for date, part in eligible.groupby("signal"):
        rday, rate = contextual_rates(bonds, date)
        env = macros.loc[pd.to_datetime(macros.date) == date]
        if date.year < 2015:
            delta = {key: 0.0 for key in macros.field.unique()}
        elif env.empty or (pd.to_datetime(env.published) >= date).any():
            raise ValueError("宏观资料截止异常")
        else:
            delta = env.set_index("field").change.to_dict()
        q = fiscal_period(date)
        period_shares = (
            ordered[(ordered.end <= q) & (ordered.notice < date)]
            .drop_duplicates("code", keep="last")
            .set_index("code")
            .shares
        )
        for row in part.itertuples():
            n0 = period_shares.get(row.code, NA)
            calculated = input_row(row.code, date, row.sector, row.shares, row.close, store, rate, delta, n0)
            calculated.update(rate_date=rday, macro_date=pd.to_datetime(env.published).max())
            out.append(calculated)
    return pd.DataFrame(out).sort_values(["signal", "code"]).reset_index(drop=True)
