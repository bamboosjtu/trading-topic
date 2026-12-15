"""共同年份及单个持有窗口的分母复核。"""

import numpy as np
import pandas as pd
from outcomes07 import CUTS, cutoff_name


def placement_stress(frame):
    """保留持有期间其他分红和换股处理，只放弃已核对的配股。"""
    lines = []
    for h, part in frame[frame.month == 9].groupby("years"):
        regular = part[part.status == "常态"]
        for name, group in [
            ("全池", part),
            ("常态全体", regular),
            ("至少30%", regular[regular.margin >= 0.30]),
        ]:
            if group.empty:
                continue
            trigger = (group.no_rights <= 0.70) & (group.no_rights_peak < 1)
            batches = group.groupby("signal")
            lines.append(
                {
                    "years": h,
                    "rule": name,
                    "n": len(group),
                    "affected": int(group.placements.gt(0).sum()),
                    "annual": (batches.no_rights.mean() ** (1 / h) - 1).mean(),
                    "loss": group.no_rights.lt(1).groupby(group.signal).mean().mean(),
                    "persistent": trigger.groupby(group.signal).mean().mean(),
                }
            )
    return pd.DataFrame(lines)


def aligned_windows(by):
    """单独给出共同年份、整段不重叠样本和空仓处理。连续批次并不独立。"""
    x = by[by.month.eq(9)].copy()
    x["annual_cash"] = x.annual.fillna(0.0)
    rows = []
    for h, part in x.groupby("years"):
        for name in ["全池", "常态全体", *[cutoff_name(c) for c in CUTS], "低PB等量"]:
            b = part[part.rule.eq(name)].sort_values("signal")
            base = part[part.rule.eq("常态全体")].set_index("year")
            for window, subset in [
                ("全期", b),
                ("共同年份", b[b.year <= 2021]),
                ("互不重叠", b[(b.year - 2015) % h == 0]),
            ]:
                if not len(subset):
                    continue
                a = subset.set_index("year")
                diff = a.annual_cash - base.loc[a.index, "annual_cash"]
                invest = a[a.n.gt(0)]
                rows.append(
                    {
                        "years": h,
                        "period": window,
                        "rule": name,
                        "n": int(a.n.sum()),
                        "cohorts": len(a),
                        "invested": len(invest),
                        "cash": int(a.n.eq(0).sum()),
                        "annual": a.annual_cash.mean(),
                        "risk": a.persistent.fillna(0.0).mean(),
                        "loss": a.loss.fillna(0.0).mean(),
                        "on_invested": invest.annual.mean(),
                        "diff": diff.mean(),
                        "wins": int((diff > 1e-12).sum()),
                        "start": a.index[0],
                        "entries": "、".join(map(str, a.index)),
                    }
                )
    return pd.DataFrame(rows)


def position_audit(frame):
    """按证券×入场日计数，和各期等权的百分比保持分列。"""
    rows = []
    for h, part in frame[frame.month == 9].groupby("years"):
        base = part[part.status == "常态"]
        for rule, block in [
            ("全池", part),
            ("常态全体", base),
            ("修复", part[part.status == "修复"]),
            ("暂缓", part[part.status == "暂缓"]),
            *[(cutoff_name(c), base[base.margin >= c]) for c in CUTS],
        ]:
            if not len(block):
                continue
            severe = block.terminal.le(0.70) & block.peak12.lt(1)
            rows.append(
                {
                    "years": h,
                    "rule": rule,
                    "n": len(block),
                    "issuers": block.code.nunique(),
                    "losses": int(block.terminal.lt(1).sum()),
                    "persistent": int(severe.sum()),
                    "observable_severe": int((severe & ~block.unknown).sum()),
                    "unknown": int(block.unknown.sum()),
                    "swaps": int(block.exchanged.sum()),
                    "cash": int(block.option.sum()),
                    "stale": int(block.stale.sum()),
                    "limit": int(block.exit_limit.sum()),
                    "large_drawdown": int(block.drawdown.le(-0.5).sum()),
                    "mdd": block.drawdown.min(),
                    "events": int(block.payouts.sum()),
                    "manual": int(block.dubious.gt(0).sum()),
                    "met": int(block.strict.eq(True).sum()),
                    "financial": int(block.model.isin(["银行", "非银"]).sum()),
                    "bank": int(block.model.eq("银行").sum()),
                    "worst": float(block.terminal.min() - 1),
                    "median": float(block.terminal.median() - 1),
                }
            )
    return pd.DataFrame(rows)


def composition(frame):
    """各组证券数、行业有效数和跨年度重复，主样本与对应门槛分别计。"""
    rows = []
    for (signal, h), part in frame[frame.month.eq(9)].groupby(["signal", "years"]):
        base = part[part.status.eq("常态")]
        for name, block in [("常态全体", base), ("至少30%", base[base.margin >= 0.30])]:
            if not len(block):
                continue
            f = block.sector.value_counts(normalize=True)
            rows.append(
                {
                    "years": h,
                    "signal": signal,
                    "rule": name,
                    "n": len(block),
                    "count": len(f),
                    "largest": f.index[0],
                    "weight": f.iloc[0],
                    "effective": 1 / (f**2).sum(),
                    "bank": block.model.eq("银行").mean(),
                    "xbank": block.model.isin(["银行", "非银"]).mean(),
                }
            )
    return pd.DataFrame(rows)


def omit_issuer(frame):
    """事后检查。每次在所有入场年同时删除一家入选企业，不以其他股票补足。"""
    rows = []
    for h, base in frame[(frame.month == 9) & frame.status.eq("常态")].groupby("years"):
        chosen = base[base.margin >= 0.30]
        years = base.signal.unique()
        for code in sorted(chosen.code.unique()):
            keep = chosen[chosen.code != code]
            subset = keep.groupby("signal").terminal.mean().pow(1 / h) - 1
            benchmark = base[base.code != code].groupby("signal").terminal.mean().pow(1 / h) - 1
            severe = keep.terminal.le(0.70) & keep.peak12.lt(1.0)
            rows.append(
                {
                    "years": h,
                    "code": code,
                    "n": int((chosen.code == code).sum()),
                    "cohorts": len(subset),
                    "annual": subset.mean(),
                    "cash": subset.reindex(years, fill_value=0.0).mean(),
                    "risk": severe.groupby(keep.signal).mean().mean(),
                    "delta": (subset - benchmark.reindex(subset.index)).mean(),
                }
            )
    return pd.DataFrame(rows)


def exit_review(o):
    event = o.exchanged | o.option | o.unknown | o.stale | o.exit_limit
    cols = [
        "code",
        "signal",
        "years",
        "entry",
        "exit",
        "status",
        "margin",
        "terminal",
        "last_mark",
        "exchanged",
        "option",
        "unknown",
        "stale",
        "exit_limit",
        "executable",
        "executable_day",
        "otc",
        "otc_day",
        "recovery",
    ]
    return o.loc[event, cols].sort_values(["code", "signal", "years"]).reset_index(drop=True)


def liquidity(frame):
    """只比较有重新报价且能卖出的延迟退出头寸。不把后来的成交日偷换为计划到期日。"""
    rows = []
    views = frame[(frame.month == 9) & (frame.stale | frame.exit_limit)]
    for h in (3, 5):
        for rule, group in [
            ("全池", views[views.years == h]),
            ("至少30%", views[(views.years == h) & views.margin.ge(0.3) & views.status.eq("常态")]),
        ]:
            available = group[group.executable.notna()]
            delay = (available.executable_day - available.exit).dt.days
            rows.append(
                {
                    "years": h,
                    "rule": rule,
                    "n": len(group),
                    "sold": len(available),
                    "unresolved": len(group) - len(available),
                    "wait_days": delay.mean() if len(available) else None,
                    "scheduled": available.terminal.mean() - 1,
                    "actual": available.executable.mean() - 1,
                }
            )
    return pd.DataFrame(rows)


def transition(frame):
    """同一股票、同一入场日持满 3 年和 5 年的成对转移。曾回本与到期回本分开。"""
    f = frame[frame.month.eq(9)]
    pair = f[f.years.eq(3)].merge(
        f.loc[f.years.eq(5), ["signal", "code", "terminal", "peak12", "unknown", "exit"]],
        on=["signal", "code"],
        how="inner",
        suffixes=("_3", "_5"),
        validate="one_to_one",
    )
    if not (pair.exit_3 < pair.exit_5).all():
        raise ValueError("持有期限错位")
    rows = []
    for label, sub in [
        ("全池", pair),
        ("常态全体", pair[pair.status == "常态"]),
        ("至少30%", pair[pair.status.eq("常态") & pair.margin.ge(0.3)]),
    ]:
        for kind, group in [
            ("三年盈利或持平", sub[sub.terminal_3 >= 1]),
            ("三年亏损", sub[sub.terminal_3 < 1]),
            ("三年严重持续", sub[(sub.terminal_3 <= 0.7) & (sub.peak12_3 < 1)]),
        ]:
            restored = group.terminal_5 >= 1.0
            underwater = (group.terminal_5 <= 0.70) & (group.peak12_5 < 1.0)
            seen = group.recovery.notna() & (group.recovery <= group.exit_5)
            rows.append(
                {
                    "rule": label,
                    "kind": kind,
                    "n": len(group),
                    "gained": int(restored.sum()),
                    "loss": int((~restored).sum()),
                    "severe": int(underwater.sum()),
                    "temporary": int((seen & ~restored).sum()),
                    "rights": int(group.unknown_5.sum()),
                }
            )
    return pd.DataFrame(rows)


def attrition(frame):
    """聚合终点右删失。完整观察的持仓外，再记录截至研究日可见的回本事件。"""
    out = []
    for h, f in frame.loc[frame.month.eq(9)].groupby("years"):
        for name, block in [
            ("全池", f),
            ("常态全体", f[f.status == "常态"]),
            ("至少30%", f[(f.status == "常态") & (f.margin >= 0.3)]),
        ]:
            lost = block[block.terminal < 1]
            for kind, items in [
                ("期末亏损", lost),
                ("严重持续", lost[lost.terminal.le(0.7) & lost.peak12.lt(1)]),
            ]:
                regained = items.recovery.notna()
                dur = (items.recovery - items.exit).dt.days
                out.append(
                    {
                        "years": h,
                        "rule": name,
                        "kind": kind,
                        "n": len(items),
                        "recovered": int(regained.sum()),
                        "median_days": dur.median() if regained.any() else None,
                        "unknown": int(items.unknown.sum()),
                        "censored": int((~regained & ~items.unknown).sum()),
                    }
                )
    return pd.DataFrame(out)


def industry_draws(frame, draws=4000, seed=20261215):
    """行业内不放回抽样。对同一证券跨年复用随机优先级，保留重复入选的可能性。"""
    summary = []
    for h, panel in frame[(frame.month == 9) & frame.status.eq("常态")].groupby("years"):
        codes = sorted(panel.code.unique())
        rng = np.random.default_rng(seed + int(h))
        weights = rng.random((len(codes), draws))
        ranks = {c: i for i, c in enumerate(codes)}
        results = []
        for stamp, candidates in panel.groupby("signal"):
            selected = candidates[candidates.margin >= 0.30]
            n = len(selected)
            if not n:
                continue
            simulated = np.zeros((3, draws))
            for sector, k in selected.groupby("sector").size().items():
                all_sector = candidates[candidates.sector == sector].sort_values("code")
                if not 1 <= k <= len(all_sector):
                    raise ValueError("行业样本不足")
                importance = weights[[ranks[c] for c in all_sector.code]]
                chosen = np.argpartition(importance, k - 1, axis=0)[:k]
                values = all_sector.terminal.to_numpy(float)
                persistent = (values <= 0.70) & (all_sector.peak12.to_numpy(float) < 1)
                for i, feature in enumerate([values, values < 1, persistent]):
                    simulated[i] += feature[chosen].sum(axis=0) / n
            simulated[0] = simulated[0] ** (1 / h) - 1
            actual = np.array(
                [
                    selected.terminal.mean() ** (1 / h) - 1,
                    selected.terminal.lt(1).mean(),
                    (selected.terminal.le(0.70) & selected.peak12.lt(1)).mean(),
                ]
            )
            results.append((actual, simulated))
        if not results:
            continue
        real = np.mean([r[0] for r in results], axis=0)
        trial = np.mean([r[1] for r in results], axis=0)
        for j, key in enumerate(["年化收益", "期末亏损", "严重持续亏损"]):
            advantage = (real[j] - trial[j]) * (1 if j == 0 else -1)
            lo, med, hi = np.quantile(trial[j], [0.025, 0.5, 0.975])
            summary.append(
                {
                    "years": h,
                    "metric": key,
                    "cohorts": len(results),
                    "draws": draws,
                    "observed": real[j],
                    "low": lo,
                    "median": med,
                    "high": hi,
                    "win": float((advantage > 1e-12).mean()),
                    "tie": float((np.abs(advantage) <= 1e-12).mean()),
                }
            )
    return pd.DataFrame(summary)
