"""仅使用可知比率的四类预警。无任何价格路径、回报或亏损标签输入。"""

from __future__ import annotations

import numpy as np
import pandas as pd

KEY = ["signal", "code"]
DIM = {"A": "资产质量", "E": "盈利中枢", "D": "债务风险", "I": "行业供需"}
CUTS = (0.2, 0.3)
LEAK = {
    "entry",
    "exit",
    "terminal",
    "quoted",
    "other",
    "vendor",
    "drawdown",
    "unknown",
    "peak12",
    "peak24",
    "years",
    "no_rights",
    "recovery",
    "persistent",
    "recovered12",
    "recovered24",
    "loss",
    "otc",
    "follow12",
    "follow24",
}
CLOCKS = [
    "asof",
    "finance_asof",
    "macro_asof",
    "last_disclosure",
    "released",
    "released_prior",
    "rate_date",
]


def ensure_visible(f):
    if set(f) & LEAK:
        raise ValueError("估值前输入混入持有结果")
    if f.duplicated(KEY).any():
        raise ValueError("同日公司重复")
    if (
        f[["signal", "code", "sector", "pb", "margin", "asof", "macro_asof", "finance_asof"]]
        .isna()
        .any(axis=None)
    ):
        raise ValueError("时点或估值输入缺失")
    if (f.pb <= 0).any() or (f.margin >= 1).any() or not np.isfinite(f[["pb", "margin"]]).all(axis=None):
        raise ValueError("估值参数不合法")
    for col in CLOCKS:
        if (f[col].notna() & f[col].ge(f.signal)).any():
            raise ValueError("当日或未来披露 " + col)
        if (f[col].notna() & f[col].gt(f["asof"])).any():
            raise ValueError("最晚披露日不一致")
    for col in ["report", "bank_end", "impairment_end", "interest_end"]:
        if (f[col].notna() & (f[col] >= f.signal)).any():
            raise ValueError("报告期错配 " + col)
    if (f.report > f.last_disclosure).any():
        raise ValueError("公告早于报告期")
    if not f.signal.dt.month.isin([5, 9, 11]).all():
        raise ValueError("未约定的入场月份")


def risk_flags(f):
    """每一项单独保存触发条件。三值逻辑中，未满足检验所需数据的项留空。"""
    ensure_visible(f)
    isbank = f.model.eq("银行")
    nonbank = f.model.eq("非银")
    business = ~(isbank | nonbank)
    realty = f.sector.eq("房地产")
    a = f.select_dtypes(include=["number"]).astype("Float64")
    out = f.copy()
    details = {name: [] for name in DIM}

    def rule(category, title, when, valid):
        # 可检验的条件为真记一次；不属于该业态或不够资料的子项全部留空。
        used = when.astype("boolean").where(valid)
        details[category].append((title, used))

    rule("A", "不良率高或上升", (a.npl >= 2) | (a.npl_change >= 0.20 - 1e-10), isbank)
    rule("A", "拨备缓冲薄", ((a.npl >= 1.5) | (a.cover_change <= -10)) & (a.cover < 150), isbank)
    rule("A", "减值上升", (a.loss_burden >= 0.02) & (a.burden_change >= 0.01), ~isbank)
    accrual = (a.ar_change >= 0.03) | (a.billed_change >= 0.03) | (a.inv_change >= 0.06)
    cash = (a.cash_margin < 0.50 * a.core_margin) | (a.cash_change <= -0.04)
    rule("A", "积压且回款弱", accrual & cash, business)
    rule("A", "其他应收积累", (a.other_ratio >= 0.50) & (a.other_change >= 0.10), business)
    rule("A", "商誉重且利润率降", (a.goodwill_ratio >= 0.30) & (a.margin_change <= -0.02), business)
    rule(
        "A",
        "金融扩表且收入下滑",
        (a.asset_gap >= 0.10) & (a.sales_growth < 0) & (a.margin_change <= -0.01),
        nonbank,
    )
    rule(
        "E",
        "扣非回报低于常态",
        (a.recent <= 0.75 * a.normal) & (a.normal - a.recent >= 0.02 - 1e-12),
        a.normal.gt(0),
    )
    rule(
        "E",
        "扣非利润和利润率双降",
        (a.core_growth <= -0.20) & (a.margin_change <= -0.01),
        f.core_growth.notna(),
    )
    rule(
        "D", "短债资金缺口", (a.funds_to_short < 1) & ((a.short_gap >= 0.15) | (a.net_debt >= 1)), business
    )
    rule("D", "净债务高且杠杆重", (a.adj_liability >= 0.75) & (a.net_debt >= 0.75), business)
    rule("D", "利息负担重", a.interest_cover < 2, business)
    rule(
        "D",
        "银行资本承压",
        (a.capital < 12) | ((a.capital < 14) & (a.capital_change <= -1 + 1e-10)),
        isbank,
    )
    rule("D", "存款占比低且下降", (a.deposits_assets < 0.60) & (a.deposit_change <= -0.02), isbank)
    rule("D", "贷款相对存款走高", (a.loan_deposit > 1) & (a.funding_change >= 0.05), isbank)
    rule("D", "非银杠杆抬升", (a.liability_ratio >= 0.85) & (a.liability_change >= 0.02), nonbank)
    rule("I", "地产量缩库存增", (a.demand < 0) & (a.supply > 0) & (a.price < 0), realty)
    rule(
        "I",
        "信贷扩张放缓",
        (a.demand_change <= -0.30)
        & ((a.price_change >= 0.15) | ((a.demand_change - a.supply_change) <= -0.50)),
        isbank,
    )
    rule("I", "流动性转弱", (a.demand_change <= -0.50) & (a.price_change >= 0.15), nonbank)
    weakness = (a.demand < 0) | (a.demand_change <= -2)
    pressure = ((a.supply - a.demand) >= 5) | (a.price_change <= -1) | (a.price <= -2)
    rule("I", "需求转弱且供给或价格承压", weakness & pressure, business & ~realty)
    peer = (a.peer_sales_growth < 0.05) & (a.peer_asset_gap >= 0.05) & (a.peer_margin_change <= -0.005)
    rule("I", "同行扩表快于收入且利润率降", peer, a.peer_count >= 3)
    why = pd.Series("", index=f.index)
    for key, rules in details.items():
        flags = pd.concat([val for _, val in rules], axis=1)
        # 至少一个分项能被检验才标记该维度有覆盖，缺数据不等于安全。
        out[key] = flags.fillna(False).any(axis=1)
        out["known_" + key] = flags.notna().any(axis=1)
        out["measured_" + key] = flags.notna().sum(axis=1)
        for title, val in rules:
            hit = val.fillna(False)
            why.loc[hit] = why.loc[hit] + key + "·" + title + "、"
    out["why"] = why.str.rstrip("、")
    out["score"] = out[list(DIM)].sum(axis=1)
    out["covered"] = out[["known_" + k for k in DIM]].sum(axis=1)
    out["thin"] = out["covered"] < 3
    return out


def warning(frame, level=2, omit=None):
    if level not in (1, 2, 3, 4):
        raise ValueError("警报数必须在 1 至 4 之间")
    if omit is not None and omit not in DIM:
        raise ValueError("未知维度")
    return frame[[k for k in DIM if k != omit]].sum(axis=1).ge(level)
