"""持有结果只在各期决策和权重冻结后连接。按入场批次等权，不串联重叠期限。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from base08 import END, FIRST, previous

INDEX = ["signal", "code"]
MAIN = [
    "base",
    "keep",
    "drop",
    "cash",
    "same_mix",
    "original_mix",
    "pb_before",
    "pb",
    "pb_clean",
    "pb_trim",
]
METRICS = [
    "annual",
    "total",
    "risk",
    "loss",
    "loss_amount",
    "severe_amount",
    "risk20",
    "risk50",
    "risk24",
    "dd50",
    "cash_share",
    "bank_share",
    "unknown",
    "exchanged",
    "option",
    "price_gap",
    "slower",
    "right_risk",
    "without_rights",
    "last_annual",
    "otc_annual",
    "quoted_annual",
    "alt_annual",
    "risk_min",
    "risk_max",
    "net",
    "active_risk",
    "active_loss",
]


def label(rows):
    z = rows.copy()
    if z.duplicated([*INDEX, "years"]).any():
        raise ValueError("持有窗口不唯一")
    if not (
        (z.entry > z.signal)
        & (z.exit > z.entry)
        & (z.exit <= END)
        & (z.exit.dt.year - z.entry.dt.year == z.years)
        & (z.entry.dt.month == z.exit.dt.month)
        & (z.signal.dt.month == z.entry.dt.month)
        & z.years.isin([3, 5])
    ).all():
        raise ValueError("不完整持有期或时间倒置")
    metrics = z[
        [
            "terminal",
            "peak12",
            "peak24",
            "drawdown",
            "last_mark",
            "other",
            "quoted",
            "no_rights",
            "no_rights_peak",
        ]
    ]
    if (
        not np.isfinite(metrics).all(axis=None)
        or not (
            z.terminal.ge(0)
            & z.peak24.ge(z.peak12)
            & z.peak12.add(1e-12).ge(z.terminal)
            & z.drawdown.between(-1, 0)
        ).all()
    ):
        raise ValueError("含息财富缺失或路径矛盾")
    if (z.terminal.eq(0) != z.unknown).any():
        raise ValueError("未定退出和零回收状态不符")
    z["loss"] = z.terminal < 1
    z["loss_amount"] = (1 - z.terminal).clip(lower=0)
    z["risk"] = z.terminal.le(0.7) & z.peak12.lt(1.0)
    z["risk20"] = z.terminal.le(0.8) & z.peak12.lt(1.0)
    z["risk50"] = z.terminal.le(0.5) & z.peak12.lt(1.0)
    z["risk24"] = z.terminal.le(0.7) & z.peak24.lt(1.0)
    z["severe_amount"] = z.loss_amount * z.risk
    z["risk_min"] = z.risk & ~z.unknown
    z["risk_max"] = z.risk | z.unknown
    z["right_risk"] = z.no_rights.le(0.7) & z.no_rights_peak.lt(1.0)
    z["dd50"] = z.drawdown.le(-0.5)
    z["slower"] = z.terminal.lt(z.csi_total)
    z["price_gap"] = z.dubious.gt(0)
    for h in [12, 24]:
        k = f"recovered{h}"
        eligible = z[f"follow{h}"] & z.loss
        if not (z[k].notna() == eligible).all():
            raise ValueError("修复随访分母不正确")
        z[k] = z[k].astype("boolean")
    return z


def horizons():
    x = previous("horizons")
    return label(x[x.signal.dt.year >= FIRST])


def batch_stats(w, rows, h):
    """w 每行是一种策略，列按公司代码对齐。未投入部分取零增长现金。"""
    if not w.columns.equals(pd.Index(rows.code.to_numpy())):
        raise ValueError("权重与公司顺序不符")
    a = w.to_numpy(float)
    if not np.isfinite(a).all() or (a < 0).any() or (a.sum(axis=1) > 1 + 1e-10).any():
        raise ValueError("组合出现负权重或外部加资")
    invested = a.sum(axis=1)
    cash = np.maximum(1.0 - invested, 0)
    cash[np.abs(cash) < 1e-12] = 0.0
    states = [
        "terminal",
        "risk",
        "loss",
        "loss_amount",
        "severe_amount",
        "risk20",
        "risk50",
        "risk24",
        "dd50",
        "bank_share",
        "unknown",
        "exchanged",
        "option",
        "slower",
        "price_gap",
        "right_risk",
        "risk_min",
        "risk_max",
    ]
    mat = rows.assign(bank_share=rows.model.eq("银行"))[states].to_numpy(float)
    result = pd.DataFrame(a @ mat, index=w.index, columns=states)
    result["rule"] = result.index
    result["n"] = np.sum(a > 0, axis=1)
    result["count_risk"] = (a > 0).astype(int) @ rows.risk.to_numpy(int)
    result["count_loss"] = (a > 0).astype(int) @ rows.loss.to_numpy(int)
    result["overlap"] = (a > 0).astype(int) @ w.loc["keep"].gt(0).to_numpy(int)
    result["cash_share"] = cash
    result["total"] = result.terminal + cash - 1
    result["annual"] = (result.total + 1) ** (1 / h) - 1
    result["net"] = (result.terminal * 0.999 / 1.001 + cash) ** (1 / h) - 1
    result["active_risk"] = result.risk / np.where(invested > 0, invested, np.nan)
    result["active_loss"] = result.loss / np.where(invested > 0, invested, np.nan)
    for col, x in [
        ("without_rights", rows.no_rights),
        ("last_annual", rows.last_mark),
        ("otc_annual", rows.otc.fillna(rows.terminal)),
        ("quoted_annual", rows.quoted),
        ("alt_annual", rows.other),
    ]:
        result[col] = (a @ x.to_numpy(float) + cash) ** (1 / h) - 1
    return result.drop(columns="terminal").reset_index(drop=True)


def evaluate(orders, future):
    dates = {}
    for (date, h), slab in future.groupby(["signal", "years"]):
        dates.setdefault(date, {})[h] = slab.set_index("code")
    batches = []
    positions = []
    for plan in orders:
        d = plan.signal
        expect = {h for h in [3, 5] if pd.Period(d, freq="M") + 12 * h <= END.to_period("M")}
        if set(dates.get(d, {})) != expect:
            raise ValueError("某批次期限遗漏或尚未到期")
        for h, t in dates[d].items():
            if not plan.universe.code.isin(t.index).all():
                raise ValueError("某证券到期路径缺失")
            merged = plan.universe.merge(
                t.drop(columns="signal"),
                left_on="code",
                right_index=True,
                how="left",
                validate="one_to_one",
            )
            stats = batch_stats(plan.weights, merged, h)
            batches.append(stats.assign(signal=d, cut=plan.cut, years=h, month=d.month, year=d.year))
            focus = ["base", "keep", "pb", "pb_before", "pb_trim", "pb_clean"]
            for name in focus:
                merged[name] = plan.weights.loc[name].gt(0).to_numpy()
            x = merged[merged[focus].any(axis=1)].copy()
            x["cut"] = plan.cut
            positions.append(x)
    return pd.concat(batches, ignore_index=True), pd.concat(positions, ignore_index=True)


def summarise(batch):
    keys = ["month", "cut", "years", "rule"]
    groups = batch.groupby(keys, sort=False)
    result = groups[METRICS].mean()
    counts = groups.agg(
        cohorts=("n", "size"),
        positions=("n", "sum"),
        invested=("n", lambda x: int(x.gt(0).sum())),
        few=("n", lambda x: int(x.between(1, 4).sum())),
        cases=("count_risk", "sum"),
        losers=("count_loss", "sum"),
        overlap=("overlap", "sum"),
        min_hold=("n", "min"),
        max_hold=("n", "max"),
        worst=("total", "min"),
    )
    return result.join(counts).reset_index()


def paired(batch, method="keep", reference="base", mode="all"):
    """同一入场年的风险和收益成对相减。主结果同时保留无信号的现金年。"""
    keys = ["signal", "month", "years", "cut", "year"]
    a = batch[batch.rule == method].set_index(keys)
    b = batch[batch.rule == reference].set_index(keys)
    if not a.index.equals(b.index):
        raise ValueError("待比较年份不一致")
    x = a[["n", "count_risk"]].copy()
    x["base_n"] = b.n
    if mode == "active":
        x = x[a.n.gt(0) & b.n.gt(0)]
    elif mode != "all":
        raise ValueError("未知对照口径")
    for k in ["risk", "loss", "annual", "loss_amount", "severe_amount", "total", "net"]:
        x[k] = a[k] - b[k]
    return x.reset_index()
