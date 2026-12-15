"""收益与本金损失分开统计。先算每一批组合，再让每个入场年份等权。"""

from __future__ import annotations

import numpy as np
import pandas as pd

CUTS = (0.0, 0.10, 0.20, 0.30, 0.40, 0.50)
EDGES = (-np.inf, -0.30, 0.0, 0.10, 0.20, 0.30, 0.40, 0.50, np.inf)
BANDS = ("低于−30%", "−30%至0%", "0%至10%", "10%至20%", "20%至30%", "30%至40%", "40%至50%", "至少50%")


def categories(margin):
    return pd.cut(margin, bins=EDGES, labels=BANDS, right=False, ordered=True)


def describe(rows, terminal="terminal", weight=None):
    if rows.empty:
        raise ValueError("空组需要单独记录")
    if rows.years.nunique() != 1 or rows.signal.nunique() != 1:
        raise ValueError("应按入场批次和期限聚合")
    h = int(rows.years.iloc[0])
    w = rows[terminal].to_numpy(float)
    if not np.isfinite(w).all() or (w < 0).any():
        raise ValueError("含息财富无效")
    if weight is None:
        weight = np.full(len(w), 1 / len(w))
    weight = np.asarray(weight, float)
    if (weight < 0).any() or not np.isclose(weight.sum(), 1.0):
        raise ValueError("组合权重无效")

    def avg(a):
        return float(np.dot(weight, np.asarray(a, float)))

    mark = avg(w)
    loss = w < 1.0
    unknown = rows.unknown.to_numpy(bool)
    peak = rows["delayed_peak" if terminal == "plus_one" else "peak12"].to_numpy()
    severe = (w <= 0.7) & (peak < 1)
    return {
        "n": len(rows),
        "total": mark - 1,
        "annual": mark ** (1 / h) - 1,
        "terminal_median": float(np.median(w)) - 1,
        "loss": avg(loss),
        "shortfall": avg(np.maximum(1 - w, 0)),
        "severe_amount": avg((1 - w) * severe),
        "loss20": avg(w <= 0.80),
        "loss30": avg(w <= 0.70),
        "loss50": avg(w <= 0.50),
        "persistent": avg(severe),
        "persist20": avg((w <= 0.80) & (peak < 1)),
        "persist50": avg((w <= 0.50) & (peak < 1)),
        "persist24": avg((w <= 0.70) & (rows.peak24.to_numpy() < 1)),
        "observed_risk": avg(severe & ~unknown),
        "possible_risk": avg(severe | unknown),
        "unknown": avg(unknown),
        "terminal_cash": avg(rows.option),
        "quoted": avg(rows.quoted) ** (1 / h) - 1,
        "last_mark": avg(rows.last_mark) ** (1 / h) - 1,
        "otc": avg(rows.otc.fillna(rows.terminal)) ** (1 / h) - 1,
        "other": avg(rows.other) ** (1 / h) - 1,
        "net10bp": (mark * (1 - 0.001) / (1 + 0.001)) ** (1 / h) - 1,
        "drawdown": avg(rows.drawdown),
        "dd50": avg(rows.drawdown <= -0.50),
        "financial": avg(rows.model.isin(["银行", "非银"])),
        "bank": avg(rows.model == "银行"),
        "top": avg(w > 2),
        "win_index": avg(w > rows.csi_total.to_numpy()),
        "best_weight": float(weight.max()),
    }


def equal_cohorts(by):
    stats = [
        "total",
        "annual",
        "terminal_median",
        "loss",
        "shortfall",
        "severe_amount",
        "loss20",
        "loss30",
        "loss50",
        "persistent",
        "persist20",
        "persist50",
        "persist24",
        "observed_risk",
        "possible_risk",
        "unknown",
        "terminal_cash",
        "quoted",
        "last_mark",
        "otc",
        "other",
        "net10bp",
        "drawdown",
        "dd50",
        "financial",
        "bank",
        "top",
        "win_index",
    ]
    lines = []
    for (month, h, strategy), block in by.groupby(["month", "years", "rule"], sort=False):
        used = block[block.n > 0]
        line = {
            "month": month,
            "years": h,
            "rule": strategy,
            "n": int(block.n.sum()),
            "cohorts": len(used),
            "empty": len(block) - len(used),
            "smallest": int(block.n.min()),
            "largest": int(block.n.max()),
        }
        if len(used):
            line.update({k: used[k].mean() for k in stats})
            line.update(
                pooled_annual=(1 + line["total"]) ** (1 / h) - 1,
                paid_or_cash=block.annual.fillna(0).mean(),
                worst=used.annual.min(),
                best=used.annual.max(),
                typical=used.annual.median(),
            )
        lines.append(line)
    return pd.DataFrame(lines)


def cutoff_name(x):
    return f"至少{round(x * 100)}%"


def matched(rows, chosen):
    """分配和入选组合完全相同的一级行业权重。行业内用所有合格标的等权，包含入选者。"""
    weights = chosen.groupby("sector").size() / len(chosen)
    ref = rows[rows.sector.isin(weights.index)]
    units = ref.groupby("sector").size()
    return ref, ref.sector.map(weights / units).to_numpy(float)


def sector_value(rows, chosen):
    """固定入选行业和每个行业家数，按同日 PB 选择。允许与模型持仓重合。"""
    counts = chosen.groupby("sector").size()
    ranked = rows[rows.sector.isin(counts.index)].sort_values(["pb", "code"])
    result = ranked[ranked.groupby("sector").cumcount() < ranked.sector.map(counts)]
    if len(result) != len(chosen):
        raise ValueError("无法匹配入选行业的样本量")
    return result


def classify(q):
    """常态组保留全部事前可定价样本。双源严检、修复、非金融及参数变动均为对照。"""
    valid = q[(q.status == "常态") & q.margin.notna()].copy()
    selected = valid[valid.margin >= 0.30]
    groups = {
        "全池": q,
        "常态全体": valid,
        "所有可估值": q[q.margin.notna()],
        "同行等量低PB": sector_value(valid, selected),
        "含修复30%": q[q.margin >= 0.30],
        "未通过常态": q[q.status != "常态"],
        "修复样本": q[q.status == "修复"],
        "不含金融": valid[~valid.model.isin(["银行", "非银"])],
        "除银行": valid[valid.model != "银行"],
        "双源严检": valid[valid.strict.eq(True)],
        "分红严检": valid[valid.dubious.eq(0)],
        "原行业": valid[~valid.supplement],
        "剔除退出未定": valid[~valid.unknown],
    }
    for cut in CUTS:
        groups[cutoff_name(cut)] = valid[valid.margin >= cut]
    groups["至少5家30%"] = selected if len(selected) >= 5 else selected.iloc[:0]
    bands = categories(valid.margin)
    for label in BANDS:
        groups["档" + label] = valid[bands == label]
    for name in ["不含金融", "除银行", "双源严检", "分红严检", "剔除退出未定", "原行业"]:
        sub = groups[name]
        groups[name + "30%"] = sub[sub.margin >= 0.30]
    for key in ("高折现率", "低折现率", "固定10%", "无短期外部", "悲观价值", "统一利率", "低PB等量"):
        if key == "低PB等量":
            groups[key] = valid.sort_values(["pb", "code"]).head(len(selected))
        else:
            groups[key] = valid[valid[key] >= 0.30]
    return groups


def rank_diagnostics(rows):
    """在同一入场横截面内做秩相关。先去行业均值，再剔除低 PB 秩的线性部分。"""

    def rank(x):
        return x.astype(float).round(10).rank()

    def centered(z):
        return z - z.groupby(rows.sector).transform("mean")

    def correlation(a, b):
        if a.var() <= 1e-20 or b.var() <= 1e-20:
            return np.nan
        return a.corr(b)

    margin = rank(rows.margin)
    wealth = rank(rows.terminal)
    low = centered(rank(-rows.pb))
    signal = centered(margin)
    gain = centered(wealth)
    risk = centered(rank(rows.terminal.le(0.70) & rows.peak12.lt(1.0)))

    def residual(x):
        return x - low * ((x @ low) / (low @ low)) if low @ low > 0 else x

    return {
        "rank_ic": correlation(margin, wealth),
        "within_ic": correlation(signal, gain),
        "pb_ic": correlation(low, gain),
        "pb_overlap": correlation(signal, low),
        "partial_ic": correlation(residual(signal), residual(gain)),
        "partial_risk": correlation(residual(signal), residual(risk)),
    }


def batch_results(outcomes):
    values = []
    diagnostic = []
    for (signal, month, h), cohort in outcomes.groupby(["signal", "month", "years"], sort=True):
        groups = classify(cohort)
        base = groups["常态全体"]
        common = {
            "signal": signal,
            "month": month,
            "year": signal.year,
            "years": h,
            "csi_annual": cohort.csi_total.iloc[0] ** (1 / h) - 1,
            "broad_annual": cohort.all_total.iloc[0] ** (1 / h) - 1,
        }
        for rule, rows in groups.items():
            stats = describe(rows) if len(rows) else {"n": 0}
            if rule in ("低PB等量", "同行等量低PB"):
                stats["overlap"] = int(rows.code.isin(groups["至少30%"].code).sum())
            values.append(dict(**common, rule=rule, **stats))
        chosen = groups["至少30%"]
        if len(chosen):
            similar, weights = matched(base, chosen)
            values.append(dict(**common, rule="同行配权", **describe(similar, weight=weights)))
            # 每个行业只让未入选者作对照，不能配对的行业两边同时移除。
            rest = base[base.margin < 0.30]
            picked = chosen[chosen.sector.isin(rest.sector)]
            if len(picked):
                matched_rest, other_weights = matched(rest, picked)
                values.append(dict(**common, rule="可匹配30%", **describe(picked)))
                values.append(
                    dict(**common, rule="同行未入选", **describe(matched_rest, weight=other_weights))
                )
            for rule, extra in [("核心次日延迟", chosen), ("全体次日延迟", base)]:
                tradable = extra[extra.plus_one.notna()]
                if len(tradable):
                    values.append(dict(**common, rule=rule, **describe(tradable, terminal="plus_one")))
        if len(base) > 3:
            diagnostic.append(
                dict(
                    **common,
                    **rank_diagnostics(base),
                    value_median=base.margin.median(),
                    count=len(base),
                    selected=len(chosen),
                )
            )
    return pd.DataFrame(values), pd.DataFrame(diagnostic)


COMPARISONS = [
    ("至少5家30%", "常态全体"),
    ("原行业30%", "原行业"),
    ("至少30%", "常态全体"),
    ("至少30%", "全池"),
    ("至少30%", "同行配权"),
    ("可匹配30%", "同行未入选"),
    ("至少30%", "低PB等量"),
    ("除银行30%", "除银行"),
    ("不含金融30%", "不含金融"),
    ("至少30%", "同行等量低PB"),
    ("含修复30%", "所有可估值"),
    ("双源严检30%", "双源严检"),
    ("分红严检30%", "分红严检"),
    ("剔除退出未定30%", "剔除退出未定"),
    ("核心次日延迟", "全体次日延迟"),
    *[(k, "常态全体") for k in ("高折现率", "低折现率", "固定10%", "无短期外部", "悲观价值", "统一利率")],
]


def compare_batches(by):
    comparisons = []
    for (month, h), window in by.groupby(["month", "years"]):
        for main, ref in COMPARISONS:
            a = window[(window.rule == main) & (window.n > 0)].set_index("signal")
            b = window[(window.rule == ref) & (window.n > 0)].set_index("signal")
            dates = a.index.intersection(b.index).sort_values()
            if not len(dates):
                continue
            a, b = a.loc[dates], b.loc[dates]
            excess = a.annual - b.annual
            worst_leave = (excess.sum() - excess.max()) / (len(dates) - 1) if len(dates) > 1 else np.nan
            comparisons.append(
                {
                    "month": month,
                    "years": h,
                    "rule": main,
                    "against": ref,
                    "n": int(a.n.sum()),
                    "cohorts": len(dates),
                    "avg": a.annual.mean(),
                    "ref": b.annual.mean(),
                    "delta": excess.mean(),
                    "wins": int((excess > 1e-12).sum()),
                    "ties": int((excess.abs() <= 1e-12).sum()),
                    "minimum": excess.min(),
                    "maximum": excess.max(),
                    "leave_best": worst_leave,
                    "loss_delta": (a.loss - b.loss).mean(),
                    "risk_delta": (a.persistent - b.persistent).mean(),
                    "risk": a.persistent.mean(),
                    "ref_risk": b.persistent.mean(),
                    "loss": a.loss.mean(),
                    "ref_loss": b.loss.mean(),
                    "fee_delta": (a.net10bp - b.net10bp).mean(),
                    "quote_delta": (a.quoted - b.quoted).mean(),
                    "mark_delta": (a.last_mark - b.last_mark).mean(),
                    "other_delta": (a.other - b.other).mean(),
                }
            )
    return pd.DataFrame(comparisons)


def remaining_loss(frame):
    """后续观察窗口不足不作未修复。完整跟踪且存续的窗口单独作分母。"""
    rows = []
    for h, slab in frame[frame.month == 9].groupby("years"):
        base = slab[slab.status == "常态"]
        for label, block in [("全池", slab), ("常态全体", base), ("至少30%", base[base.margin >= 0.30])]:
            loss = block[block.terminal < 1.0]
            chronic = loss[(loss.terminal <= 0.70) & (loss.peak12 < 1.0)]
            for k, v in [("亏损", loss), ("严重持续", chronic)]:
                for n in (12, 24):
                    complete = v[v[f"follow{n}"].eq(True)]
                    repaired = complete[f"recovered{n}"].eq(True)
                    rows.append(
                        {
                            "years": h,
                            "rule": label,
                            "kind": k,
                            "months": n,
                            "positions": len(block),
                            "n": len(v),
                            "unknown": int(v.unknown.sum()),
                            "complete": len(complete),
                            "incomplete": len(v) - len(complete),
                            "repaired": int(repaired.sum()),
                            "unresolved": int((~repaired).sum()),
                            "fraction": float(repaired.mean()) if len(repaired) else np.nan,
                        }
                    )
    return pd.DataFrame(rows)
