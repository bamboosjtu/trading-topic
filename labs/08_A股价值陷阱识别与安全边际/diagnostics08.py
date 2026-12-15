"""同一批历史里的反证与亏损跟踪。所有检查都保持主信号不变。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from risk08 import DIM

SEED = 20261215
CORE = ("base", "keep", "pb", "pb_clean", "pb_before", "pb_trim")


def chamber(pos):
    return pos[pos.signal.dt.month == 9].copy()


def classify(pos):
    rows = []
    eligible = pos[pos.base].copy()
    for (month, c, h), q in eligible.groupby([eligible.signal.dt.month, "cut", "years"]):
        for name, omit in [("keep", ~q.keep), *[(k, q[k]) for k in DIM]]:
            events = q.risk
            cut = q[omit]
            n = int(events.sum())
            miss = int((~omit & events).sum())
            caught = n - miss
            win = cut.terminal.gt(1.0)
            rows.append(
                {
                    "month": month,
                    "cut": c,
                    "years": h,
                    "method": name,
                    "total": len(q),
                    "caught": caught,
                    "n": len(cut),
                    "kept": len(q) - len(cut),
                    "cases": n,
                    "missed": miss,
                    "up": int(win.sum()),
                    "doubled": int(cut.terminal.ge(2.0).sum()),
                    "not_severe": len(cut) - caught,
                    "positive_rate": win.mean(),
                    "precision": caught / len(cut) if len(cut) else np.nan,
                    "recall": caught / n if n else np.nan,
                    "distinct": q.code.nunique(),
                    "removed": cut.code.nunique(),
                    "kept_issuers": q.loc[~omit, "code"].nunique(),
                    "affected": q.loc[events, "code"].nunique(),
                    "bank": int(q.loc[~omit, "model"].eq("银行").sum()),
                    "unknown": int(q.unknown.sum()),
                }
            )
    return pd.DataFrame(rows)


def follow(pos):
    """延长跟踪只比较完整批次；另列可观察到的修复和未能跟满者。"""
    rows = []
    for (c, h), part in chamber(pos).groupby(["cut", "years"]):
        for rule in ("base", "keep", "pb", "pb_clean"):
            q = part[part[rule]]
            for name in ("loss", "risk"):
                v = q[q[name]]
                for months in [12, 24]:
                    ok = q[f"follow{months}"].eq(True)
                    g = v[v[f"follow{months}"].eq(True)]
                    hit = int(g[f"recovered{months}"].eq(True).sum())
                    stable = q[ok].copy()
                    stable["still"] = stable[name] & stable[f"recovered{months}"].eq(False)
                    rate = stable.groupby("signal").still.mean().mean()
                    rows.append(
                        {
                            "cut": c,
                            "years": h,
                            "rule": rule,
                            "kind": name,
                            "months": months,
                            "cases": len(v),
                            "complete": len(g),
                            "recovered": hit,
                            "unrecovered": len(g) - hit,
                            "short": len(v) - len(g),
                            "rate": hit / len(g) if len(g) else np.nan,
                            "eligible": len(stable),
                            "further_rate": float(rate) if pd.notna(rate) else np.nan,
                            "ever": int(v.recovery.notna().sum()),
                            "unresolved": int(v.unknown.sum()),
                            "censored": int((v.recovery.isna() & ~v.unknown).sum()),
                        }
                    )
    return pd.DataFrame(rows)


def horizons_bridge(pos):
    f = chamber(pos)
    records = []
    for c, part in f.groupby("cut"):
        for k in ["base", "keep", "pb", "pb_clean"]:
            pool = part[part[k]]
            left = pool[pool.years == 3]
            right = pool[pool.years == 5]
            q = left.merge(right, on=["signal", "code"], suffixes=("_3", "_5"), validate="one_to_one")
            if len(q) != len(right):
                raise ValueError("同一笔投资的期限匹配有误")
            for test, mask in [("all", q.code.notna()), ("loss", q.loss_3), ("risk", q.risk_3)]:
                z = q[mask]
                records.append(
                    {
                        "cut": c,
                        "rule": k,
                        "kind": test,
                        "n": len(z),
                        "loss3": int(z.loss_3.sum()),
                        "loss5": int(z.loss_5.sum()),
                        "risk3": int(z.risk_3.sum()),
                        "risk5": int(z.risk_5.sum()),
                        "healed": int((~z.loss_5).sum()),
                        "deepened": int((~z.risk_3 & z.risk_5).sum()),
                        "return_then_lost": int(((z.recovery_3 <= z.exit_5) & z.loss_5).sum()),
                    }
                )
    return pd.DataFrame(records)


def window_checks(batch):
    sep = batch.loc[batch.month == 9]
    results = []
    for (c, h), slab in sep.groupby(["cut", "years"]):
        case = slab[slab.rule == "keep"].set_index("year")
        orig = slab[slab.rule == "base"].set_index("year")
        for rule in ["base", "pb", "pb_clean"]:
            ref = slab[slab.rule.eq(rule)].set_index("year")
            time = case.index
            samples = [
                ("全部", time),
                ("共同年份", time[time <= 2021]),
                ("前段", time[time <= 2018]),
                ("后段", time[time >= 2019]),
                ("至少五家", time[case.n >= 5]),
            ]
            for shift in range(h):
                samples.append((f"错开{shift}年", time[(time - 2015) % h == shift]))
            for label, index in samples:
                if not len(index):
                    continue
                a = case.loc[index]
                b = ref.loc[index]
                d = a.annual - b.annual
                r = a.risk - b.risk
                results.append(
                    {
                        "cut": c,
                        "years": h,
                        "ref": rule,
                        "window": label,
                        "cohorts": len(index),
                        "periods": "、".join(map(str, index)),
                        "n": a.n.sum(),
                        "base_n": orig.loc[index].n.sum(),
                        "annual": a.annual.mean(),
                        "annual_gap": d.mean(),
                        "wins": int(d.gt(1e-12).sum()),
                        "risk": a.risk.mean(),
                        "ref_risk": b.risk.mean(),
                        "risk_gap": r.mean(),
                        "improved": int(r.lt(-1e-12).sum()),
                        "worse": int(r.gt(1e-12).sum()),
                        "loss_gap": (a.loss - b.loss).mean(),
                        "amount_gap": (a.loss_amount - b.loss_amount).mean(),
                        "min_risk_gap": (r.sum() - r.max()) / (len(r) - 1) if len(r) > 1 else np.nan,
                        "max_risk_gap": (r.sum() - r.min()) / (len(r) - 1) if len(r) > 1 else np.nan,
                    }
                )
    return pd.DataFrame(results)


def remove_one(pos):
    """在门槛和筛后两组同时移除某发行人。某批变空时两侧各按现金计，不补买。"""
    out = []
    for (c, h), part in chamber(pos).query("base").groupby(["cut", "years"]):
        names = sorted(part.code.unique())
        results = {k: [] for k in ["gross", "risk", "net", "keep_risk"]}
        empty = []
        for _, g in part.groupby("signal"):
            vector = g.code.to_numpy()[:, None] != np.asarray(names)[None, :]
            kept = vector & g.keep.to_numpy()[:, None]
            empty.append(kept.sum(axis=0) == 0)
            for key, mask in [("gross", vector), ("net", kept)]:
                n = np.maximum(mask.sum(axis=0), 1)
                wealth = 1 + (g.terminal.to_numpy() - 1) @ mask / n
                results[key].append(wealth ** (1 / h) - 1)
                results["risk" if key == "gross" else "keep_risk"].append(g.risk.to_numpy(float) @ mask / n)
        by = {k: np.mean(v, axis=0) for k, v in results.items()}
        out.append(
            pd.DataFrame(
                {
                    "cut": c,
                    "years": h,
                    "code": names,
                    "empty_years": np.sum(empty, axis=0),
                    "before": by["gross"],
                    "after": by["net"],
                    "annual_gap": by["net"] - by["gross"],
                    "risk_gap": by["keep_risk"] - by["risk"],
                    "keep_risk": by["keep_risk"],
                }
            )
        )
    return pd.concat(out, ignore_index=True)


def draw_controls(pos, draws=4000):
    """保留家数的反事实。相同发行人在每次抽样的不同年份共享优先级。"""
    out = []
    for (c, h), part in chamber(pos).query("base").groupby(["cut", "years"]):
        names = sorted(part.code.unique())
        order = {code: i for i, code in enumerate(names)}
        generator = np.random.default_rng(SEED + 100 * c + h)
        priority = generator.random((draws, len(names)))
        years = part.signal.nunique()
        for condition in ["count", "sector"]:
            trials = np.zeros((draws, 4))
            truth = np.zeros(4)
            for _, block in part.groupby("signal"):
                g = block.sort_values("code").reset_index(drop=True)
                labels = g[["terminal", "risk", "loss", "loss_amount"]].to_numpy(float)
                active = g.keep.to_numpy(bool)
                n = int(active.sum())
                if not n:
                    continue
                selected = labels[active].mean(axis=0)
                selected[0] = selected[0] ** (1 / h) - 1.0
                truth += selected
                if condition == "sector":
                    clusters = g.groupby("sector").indices.values()
                else:
                    clusters = [np.arange(len(g))]
                ids = g.code.map(order).to_numpy()
                average = np.zeros_like(trials)
                for idx in clusters:
                    count = int(active[idx].sum())
                    if not count:
                        continue
                    if count == len(idx):
                        average += labels[idx].sum(axis=0)
                    else:
                        keep = np.argsort(priority[:, ids[idx]], axis=1)[:, :count]
                        average += labels[idx[keep]].sum(axis=1)
                average /= n
                average[:, 0] = average[:, 0] ** (1 / h) - 1
                trials += average
            trials /= years
            truth /= years
            for j, metric in enumerate(["annual", "risk", "loss", "loss_amount"]):
                advantage = (truth[j] - trials[:, j]) * (1 if j == 0 else -1)
                lower, mid, upper = np.quantile(trials[:, j], [0.025, 0.5, 0.975])
                out.append(
                    {
                        "cut": c,
                        "years": h,
                        "mode": condition,
                        "draws": draws,
                        "metric": metric,
                        "real": truth[j],
                        "p025": lower,
                        "median": mid,
                        "p975": upper,
                        "beat": (advantage > 1e-12).mean(),
                        "tie": (abs(advantage) <= 1e-12).mean(),
                    }
                )
    return pd.DataFrame(out)


def signatures(pos):
    rows = []
    for (c, h), part in chamber(pos).query("base").groupby(["cut", "years"]):
        patterns = part[list(DIM)].apply(lambda x: "".join(x.index[x]), axis=1)
        for k, s in patterns.groupby(patterns):
            g = part.loc[s.index]
            rows.append(
                {
                    "cut": c,
                    "years": h,
                    "pattern": k or "无",
                    "n": len(g),
                    "firms": g.code.nunique(),
                    "removed": len(g) - g.keep.sum(),
                    "losses": g.loss.sum(),
                    "severe": g.risk.sum(),
                    "mean": g.terminal.mean() - 1,
                    "winners": (g.terminal > 1).sum(),
                }
            )
    return pd.DataFrame(rows)


def gap_sources(batches):
    """把是否退出某行业、同行选股和现金效应分开。现金从原批次切出的终值贡献可相加。"""
    out = []
    for (cut, h), f in batches[batches.month.eq(9)].groupby(["cut", "years"]):
        p = f.set_index(["rule", "signal"])
        base = p.loc["base"].sort_index()
        after = p.loc["keep"].sort_index()
        bridge = p.loc["same_mix"].sort_index()
        cash = p.loc["cash"].sort_index()
        for k in ["annual", "risk", "loss", "loss_amount", "severe_amount", "total"]:
            out.append(
                {
                    "cut": cut,
                    "years": h,
                    "metric": k,
                    "before": base[k].mean(),
                    "after": after[k].mean(),
                    "gap": (after[k] - base[k]).mean(),
                    "sector": (bridge[k] - base[k]).mean(),
                    "within": (after[k] - bridge[k]).mean(),
                    "reserve": cash[k].mean(),
                    "reweight": (after[k] - cash[k]).mean(),
                }
            )
    return pd.DataFrame(out)


def cash_attribution(pos):
    """以每批起始本金为分母，拆出被剔除亏损和盈利的贡献。"""
    records = []
    for (c, h), part in chamber(pos).query("base").groupby(["cut", "years"]):
        for sig, g in part.groupby("signal"):
            dropped = g[~g.keep].terminal - 1
            denominator = len(g)
            avoided = -dropped.clip(upper=0).sum() / denominator
            missed = dropped.clip(lower=0).sum() / denominator
            records.append(
                {
                    "cut": c,
                    "years": h,
                    "signal": sig,
                    "original": denominator,
                    "removed": len(dropped),
                    "cash": len(dropped) / denominator,
                    "avoided": avoided,
                    "missed": missed,
                    "net": avoided - missed,
                }
            )
    return pd.DataFrame(records)


def audit_results(batch, pos, draws=4000):
    return {
        "hit": classify(pos),
        "tracking": follow(pos),
        "bridge": horizons_bridge(pos),
        "window": window_checks(batch),
        "issuer": remove_one(pos),
        "simulation": draw_controls(pos, draws),
        "patterns": signatures(pos),
        "attribution": gap_sources(batch),
        "cash": cash_attribution(pos),
    }
