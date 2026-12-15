"""只发布交互所需的历史派生比率。动态低 PB 以当年原门槛覆盖到的行业为候选。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from cycles08 import ROUTE
from measure08 import horizons

FIELDS = [
    "code",
    "prior_label",
    "sector",
    "year",
    "month",
    "years",
    "margin",
    "pb",
    "flags",
    "known",
    "why",
    "terminal",
    "peak12",
    "peak24",
    "drawdown",
    "entry",
    "exit",
    "recovery",
    "asof",
]

FIELDS += [
    "signal",
    "report",
    "bank_end",
    "released",
    "impairment_end",
    "interest_end",
    "model",
    "normal",
    "recent",
    "core_growth",
    "margin_change",
    "npl",
    "npl_change",
    "cover",
    "cover_change",
    "capital",
    "capital_change",
    "loan_deposit",
    "funding_change",
    "deposits_assets",
    "deposit_change",
    "loss_burden",
    "burden_change",
    "ar_change",
    "billed_change",
    "inv_change",
    "cash_margin",
    "cash_change",
    "core_margin",
    "other_ratio",
    "other_change",
    "goodwill_ratio",
    "net_debt",
    "interest_cover",
    "short_gap",
    "funds_to_short",
    "adj_liability",
    "liability_ratio",
    "liability_change",
    "asset_gap",
    "sales_growth",
    "demand",
    "supply",
    "price",
    "demand_change",
    "supply_change",
    "price_change",
    "peer_count",
    "peer_asset_gap",
    "peer_sales_growth",
    "peer_margin_change",
    "demand_month",
    "supply_month",
    "price_month",
    "macro_asof",
]


def interactive(t):
    d = t["decisions"].copy()
    # 改变警报只能使入选行业缩小。保留每个相关行业的完整常态池用于同行排序。
    anchors = d[d.margin >= 0.2][["signal", "sector"]].drop_duplicates()
    peers = d.merge(anchors, on=["signal", "sector"], how="inner", validate="many_to_one")
    peers["flags"] = sum(peers[k].astype(int) * (1 << i) for i, k in enumerate("AEDI"))
    peers["known"] = sum(peers["known_" + k].astype(int) * (1 << i) for i, k in enumerate("AEDI"))
    x = peers.merge(horizons(), on=["signal", "code"], validate="one_to_many")
    x["year"] = x.signal.dt.year
    x["month"] = x.signal.dt.month
    for k in [
        "entry",
        "exit",
        "recovery",
        "asof",
        "report",
        "signal",
        "bank_end",
        "released",
        "impairment_end",
        "interest_end",
        "macro_asof",
    ]:
        x[k] = x[k].dt.strftime("%Y-%m-%d")
    if set(d.signal.unique()) != set(pd.to_datetime(x.signal).unique()):
        raise ValueError("前端窗口遗漏")
    # 财务比率展示用八位小数，保留收益及排序所需的原始精度。
    for col in x[FIELDS].select_dtypes("float"):
        if col not in ("margin", "pb", "terminal", "peak12", "peak24"):
            x[col] = x[col].round(8)
    # 三年、五年共用同一个当期截面，避免在页面重复嵌入财务数据。
    forward = ["years", "terminal", "peak12", "peak24", "drawdown", "entry", "exit", "recovery"]
    before = [k for k in FIELDS if k not in forward]
    x = x.sort_values(["signal", "code", "years"])
    x["key"] = x.groupby(["signal", "code"], sort=False).ngroup()

    def encode(frame):
        return frame.to_json(orient="split", index=False, double_precision=14, force_ascii=False)

    payload = "[" + encode(x.drop_duplicates("key")[before]) + "," + encode(x[["key", *forward]]) + "]"
    raw = Path(__file__).with_name("explore_template.html").read_text(encoding="utf8")
    if raw.count("/*DATA*/null") != 1:
        raise ValueError("找不到输入位置")
    raw = raw.replace("/*ROUTES*/{}", json.dumps(ROUTE, ensure_ascii=False))
    return raw.replace("/*DATA*/null", payload.replace("<", r"\u003c").replace(">", r"\u003e"))
