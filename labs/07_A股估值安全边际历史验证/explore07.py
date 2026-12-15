"""用派生比率生成独立页面。只发布 9 月主样本的公司级衍生量。"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

FIELDS = [
    "code",
    "prior_label",
    "year",
    "years",
    "sector",
    "model",
    "status",
    "strict",
    "margin",
    "terminal",
    "drawdown",
    "peak12",
    "peak24",
    "unknown",
    "exchanged",
    "bank",
    "pb",
    "高折现率",
    "低折现率",
    "固定10%",
    "无短期外部",
]


def scalar(x):
    if pd.isna(x):
        return None
    if hasattr(x, "item"):
        x = x.item()
    if isinstance(x, float):
        return round(x, 10) if math.isfinite(x) else None
    return x


def interactive(t):
    x = t["outcomes"]
    x = x.loc[(x.month == 9) & (x.signal.dt.year >= 2015) & (x.status != "暂缓")].copy()
    x["year"] = x.signal.dt.year
    x["bank"] = x.model.eq("银行")
    x = x.sort_values(["year", "years", "code"])
    matrix = [[scalar(v) for v in row] for row in x[FIELDS].itertuples(index=False, name=None)]
    payload = json.dumps([FIELDS, matrix], ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    template = Path(__file__).with_name("explore_template.html").read_text(encoding="utf8")
    return template.replace("/*POSITIONS*/[]", payload.replace("<", r"\u003c").replace(">", r"\u003e"))
