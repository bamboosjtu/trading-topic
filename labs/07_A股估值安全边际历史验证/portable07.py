"""离线重放。估值输入和持有结果分层，计算估值时不可访问未来收益。"""

from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
from archives07 import HOME
from experiment07 import evaluate, variants
from residual07 import value
from signals07 import as_business

PROOF = HOME / "evidence"
DECISION = [
    "code",
    "signal",
    "sector",
    "model",
    "status",
    "reason",
    "report",
    "last_disclosure",
    "macro_date",
    "rate_date",
    "supplement",
    "prior_label",
    "n",
    "dual_years",
    "dual_ttm",
    "strict",
    "extra_strict",
    "conflicts",
    "book_check",
    "share_change",
    "pb",
    "normal",
    "recent",
    "iqr",
    "turnover",
    "loan",
    "working",
    "slip",
    "weak",
    "borrowing",
    "rf",
]
FUTURE = [
    "code",
    "signal",
    "years",
    "entry",
    "exit",
    "terminal",
    "quoted",
    "other",
    "vendor",
    "last_mark",
    "drawdown",
    "no_rights",
    "no_rights_peak",
    "placements",
    "peak12",
    "peak24",
    "unknown",
    "exchanged",
    "option",
    "stale",
    "exit_limit",
    "executable",
    "executable_day",
    "otc",
    "otc_day",
    "payouts",
    "other_actions",
    "dubious",
    "matched_days",
    "plus_one",
    "delayed_peak",
    "follow12",
    "follow24",
    "recovered12",
    "recovered24",
    "recovery",
    "csi_total",
    "all_total",
    "csi_price",
]
DATES = [
    "signal",
    "entry",
    "exit",
    "report",
    "last_disclosure",
    "macro_date",
    "rate_date",
    "recovery",
    "otc_day",
    "executable_day",
    "day",
]


def pack(table):
    """以按行的 JSON 保存派生变量，保留小数精度，不使用可执行对象序列化。"""
    rows = table.copy()
    for k in DATES:
        if k in rows:
            rows[k] = pd.to_datetime(rows[k]).dt.strftime("%Y-%m-%d")
    # split 形态仅保存一份字段名。原始报价、财务表、网站内容不随结果分发。
    text = rows.to_json(orient="split", index=False, double_precision=14, force_ascii=False)
    return gzip.compress(text.encode("utf8"), compresslevel=8, mtime=0)


def unpack(buf):
    data = json.loads(gzip.decompress(buf))
    f = pd.DataFrame(data["data"], columns=data["columns"])
    for k in DATES:
        if k in f:
            f[k] = pd.to_datetime(f[k], format="%Y-%m-%d")
    return f


def projection(t):
    s = t["signals"].reindex(columns=DECISION).sort_values(["signal", "code"])
    future = t["outcomes"][FUTURE].sort_values(["signal", "code", "years"])
    return {
        "features": pack(s),
        "horizons": pack(future),
        "economic": pack(t["macro"][["date", "field", "last", "published", "change"]]),
        "coverage": pack(t["market_counts"]),
        "beijing": pack(t["beijing"]),
        "yields": pack(t["rates"][["signal", "day", "rate", "official", "diff_bp"]]),
    }


def reprice(s, deltas):
    """账面权益统一设为 1，将未复权价格改写成 P/B，得到相同安全边际。"""
    if s.duplicated(["signal", "code"]).any() or set(s.columns) != set(DECISION):
        raise ValueError("估值输入重复或多出未来字段")
    s = s.copy()
    s["book"] = 1.0
    s["price"] = s.pb
    s["reference"] = np.nan
    s["margin"] = np.nan
    env = {pd.Timestamp(k): v.set_index("field").change.to_dict() for k, v in deltas.groupby("date")}
    zero = {k: 0.0 for k in deltas.field.unique()}
    for i in ("working", "slip", "borrowing", "loan"):
        s[i] = s[i].astype(float)
    valid = s.reason.eq("通过")
    if not s.loc[valid, "status"].isin(["常态", "修复"]).all():
        raise ValueError("适用性标记缺失")
    if not (
        (s.last_disclosure < s.signal)
        & (s.rate_date < s.signal)
        & ((s.signal.dt.year < 2015) | (s.macro_date < s.signal))
    )[valid].all():
        raise ValueError("存在超前披露")
    for row in s[valid].itertuples():
        score = env[row.signal] if row.signal.year >= 2015 else zero
        val, _ = value(as_business(row), score, row.rf)
        s.at[row.Index, "reference"] = val["value"]
        s.at[row.Index, "margin"] = 1 - row.pb / val["value"]
    return variants(s, deltas)


def replay(payload=None):
    def read(key):
        return unpack((PROOF / (key + ".json.gz")).read_bytes() if payload is None else payload[key])

    macro = read("economic")
    if not (pd.to_datetime(macro.published) < pd.to_datetime(macro.date)).all():
        raise ValueError("宏观观察超时")
    signals = reprice(read("features"), macro)
    result = read("horizons")
    result["year"] = result.signal.dt.year
    result["month"] = result.signal.dt.month
    for k in ("recovered12", "recovered24"):
        result[k] = result[k].astype("boolean")
    outcomes = result.merge(signals, on=["signal", "code"], how="left", validate="many_to_one")
    if (
        outcomes.reason.isna().any()
        or outcomes.duplicated(["code", "signal", "years"]).any()
        or not ((outcomes.entry > outcomes.signal) & (outcomes.exit > outcomes.entry)).all()
        or not (outcomes.exit.dt.year - outcomes.entry.dt.year == outcomes.years).all()
    ):
        raise ValueError("收益路径与信号不对应")
    outcomes["status"] = outcomes.status.fillna("暂缓")
    outcomes["model"] = outcomes.model.fillna("未映射")
    outcomes["sector"] = outcomes.sector.fillna("未映射")
    return dict(
        signals=signals,
        outcomes=outcomes,
        macro=macro,
        market_counts=read("coverage"),
        beijing=read("beijing"),
        rates=read("yields"),
        **evaluate(outcomes),
    )


def identical(a, b):
    for key, cols in [
        ("signals", ["signal", "code"]),
        ("thresholds", ["month", "years", "rule"]),
        ("batches", ["signal", "years", "rule"]),
        ("repair", ["years", "rule", "kind", "months"]),
        ("comparisons", ["month", "years", "rule", "against"]),
        ("windows", ["years", "period", "rule"]),
        ("positions", ["years", "rule"]),
        ("tail", ["years", "rule", "kind"]),
        ("concentration", ["years", "signal", "rule"]),
        ("randomized", ["years", "metric"]),
        ("liquidity", ["years", "rule"]),
        ("transition", ["rule", "kind"]),
        ("omit", ["years", "code"]),
        ("subscriptions", ["years", "rule"]),
        ("rank_ic", ["signal", "years"]),
        ("earlier", ["signal", "years", "rule"]),
    ]:
        x = a[key].set_index(cols).sort_index()
        y = b[key].set_index(cols).sort_index()
        if not x.index.equals(y.index):
            raise ValueError(f"复算未覆盖全部记录 {key}")
        if key == "signals":
            targets = ["margin", "高折现率", "低折现率", "固定10%", "无短期外部", "悲观价值", "统一利率"]
        else:
            targets = list(x.select_dtypes("number").columns)
        np.testing.assert_allclose(
            x[targets].to_numpy(float),
            y[targets].to_numpy(float),
            equal_nan=True,
            rtol=0,
            atol=1e-9,
            err_msg=key,
        )
