"""先冻结每期买入名单和权重，再交给回报层。允许整批现金，不把被排除的亏损默认为收益。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from risk08 import CUTS, DIM, ensure_visible

LABEL = {
    "base": "原安全边际",
    "keep": "两类预警后",
    "drop": "被剔除",
    "cash": "剔除留现金",
    "same_mix": "原候选按保留行业配权",
    "original_mix": "保留者按原行业配权",
    "pb_before": "按原家数同行低 PB",
    "pb": "按保留家数同行低 PB",
    "pb_clean": "先排险再匹配低 PB",
    "pb_trim": "原低 PB 直接剔除",
    "one": "一类即剔除",
    "three": "三类才剔除",
    "subset": "20% 至不足 30%",
    "subset_keep": "窄档筛后",
    "rest": "原组去银行",
    "rest_keep": "筛后去银行",
    "finance_out": "原组去金融",
    "finance_keep": "筛后去金融",
    "property_out": "原组去地产",
    "property_keep": "筛后去地产",
    "bank": "只看银行",
    "bank_keep": "只看银行筛后",
    "strict": "原估值严检",
    "strict_keep": "严检筛后",
    "full": "四类可检验",
    "full_keep": "四类可检验筛后",
    "single": "允许单源诊断",
    "high": "成本加一点",
    "high_keep": "成本加一点筛后",
    "low": "成本减一点",
    "low_keep": "成本减一点筛后",
    "normal": "全部常态",
    **{"only_" + k: "仅查" + v for k, v in DIM.items()},
    **{"except_" + k: "取消" + v for k, v in DIM.items()},
}


def equal(mask):
    x = np.asarray(mask, dtype=bool)
    return x.astype(float) / max(1, int(x.sum()))


def peer_weights(sector, pb, code, reference, allowed=None, cheap=True):
    """逐行业严格匹配。低 PB 要求足量；配权时缺少整个行业则留现金。"""
    sector, pb, code = map(np.asarray, (sector, pb, code))
    want = np.asarray(reference, bool)
    pool = np.ones(len(want), bool) if allowed is None else np.asarray(allowed, bool)
    out = np.zeros(len(want))
    if not want.any():
        return out
    if not (np.isfinite(pb).all() and (pb > 0).all()):
        raise ValueError("市净率缺失")
    industries, sizes = np.unique(sector[want], return_counts=True)
    for g, num in zip(industries, sizes, strict=True):
        pos = np.flatnonzero((sector == g) & pool)
        if cheap:
            if len(pos) < num:
                raise ValueError("同行家数无法匹配")
            chosen = pos[np.lexsort((code[pos], pb[pos]))[:num]]
            out[chosen] = 1 / want.sum()
        elif len(pos):
            out[pos] = num / want.sum() / len(pos)
    return out


@dataclass(frozen=True)
class Plan:
    signal: pd.Timestamp
    cut: int
    universe: pd.DataFrame
    weights: pd.DataFrame


def decide(rows, cut):
    """输入严格限制在一个建仓时点，所有选择都在未来标签打开前完成。"""
    ensure_visible(rows)
    if rows.empty or rows.signal.nunique() != 1 or cut not in (20, 30):
        raise ValueError("请传入单期数据和 20 或 30 门槛")
    x = rows.sort_values("code").reset_index(drop=True)
    if x.code.duplicated().any():
        raise ValueError("同一公司重复")
    baseline = x.margin.ge(cut / 100).to_numpy()
    safe = x.score.lt(2).to_numpy()
    take = baseline & safe
    code = x.code.to_numpy(str)
    sector = x.sector.to_numpy(str)
    pb = x.pb.to_numpy(float)

    def peer(target, scope=None, cheap=True):
        return peer_weights(sector, pb, code, target, scope, cheap)

    pb_all = peer(baseline)
    w = {
        "base": equal(baseline),
        "keep": equal(take),
        "drop": equal(baseline & ~safe),
        "cash": equal(baseline) * safe,
        "same_mix": peer(take, baseline, False),
        "original_mix": peer(baseline, take, False),
        "pb_before": pb_all,
        "pb": peer(take),
        "pb_clean": peer(take, safe),
        "pb_trim": equal((pb_all > 0) & safe),
        "one": equal(baseline & x.score.eq(0)),
        "three": equal(baseline & x.score.lt(3)),
        "normal": equal(np.ones(len(x), bool)),
    }
    for k in DIM:
        w["only_" + k] = equal(baseline & ~x[k])
        w["except_" + k] = equal(baseline & (x.score - x[k].astype(int) < 2))
    for key, alt, scope in [
        ("rest", "rest_keep", x.model.ne("银行")),
        ("finance_out", "finance_keep", ~x.model.isin(["银行", "非银"])),
        ("property_out", "property_keep", x.sector.ne("房地产")),
        ("bank", "bank_keep", x.model.eq("银行")),
        ("strict", "strict_keep", x.strict.astype(bool)),
        ("full", "full_keep", x.covered.eq(4)),
    ]:
        w[key] = equal(baseline & scope)
        w[alt] = equal(take & scope)
    if cut == 20:
        band = baseline & x.margin.lt(0.30)
        w["subset"] = equal(band)
        w["subset_keep"] = equal(band & safe)
    for name, col in [("high", "高折现率"), ("low", "低折现率")]:
        w[name] = equal(x[col].ge(cut / 100))
        w[name + "_keep"] = equal(x[col].ge(cut / 100) & safe)
    w["single"] = equal(baseline & x.expanded_score.lt(2))
    df = pd.DataFrame(w, index=code).T
    if (df.sum(axis=1) > 1 + 1e-10).any() or df.lt(0).any(axis=None) or df.isna().any(axis=None):
        raise ValueError("入选权重错误")
    return Plan(x.signal.iat[0], cut, x, df)


def plans(decisions):
    result = []
    for _, slab in decisions.groupby("signal", sort=True):
        for cut in CUTS:
            result.append(decide(slab, int(cut * 100)))
    return result
