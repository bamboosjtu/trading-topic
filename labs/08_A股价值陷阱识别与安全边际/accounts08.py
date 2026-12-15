"""Lab 08 补充财报的时点连接、双源核对和质量审计。不读取持有结果。"""

from __future__ import annotations

import gzip
import json
import re

import numpy as np
import pandas as pd
from base08 import LOCAL, SEVEN, universe
from collect08 import sina_income, sources

BAL = {
    "assets": ("TOTASSET", "TOTAL_ASSETS"),
    "liab": ("TOTLIAB", "TOTAL_LIABILITIES"),
    "other_receivable": ("OTHERRECETOT OTHERRECE", "TOTAL_OTHER_RECE"),
    "goodwill": ("GOODWILL", "GOODWILL"),
    "current_due": ("DUENONCLIAB", "NONCURRENT_LIAB_1YEAR"),
    "bonds": ("BDSPAYA", "BOND_PAYABLE"),
    "presale": ("ADVAPAYM DEPORECE", "ADVANCE_RECEIVABLES"),
    "deposit": ("CLIEDEPO", "ACCEPT_DEPOSIT"),
    "contract": ("CONTRACTASSET", "CONTRACT_ASSET"),
}
GROUPS = {
    "bal": ["face", "parent", "ar", "inventory", "advance", "short", "long", "currency", "loans", *BAL],
    "main": ["sales", "core", "operating"],
    "cf": ["ocf"],
    "income": ["impairment", "operating_profit", "interest"],
}
KEY = ["code", "period"]
TIME = ["code", "signal", "period"]
FILING = SEVEN / "data/normalized"


def item_value(row, aliases):
    for k in aliases.split():
        if k in row and pd.notna(row[k]) and row[k] != "":
            return float(row[k])
    return np.nan


def charges(row, origin):
    """减值损失列按正号，负数表示损失的收益式披露反向。同类金额不叠加。"""
    if origin == "sn":
        choices = [("ASSEIMPALOSSPROFIT", "ASSEIMPALOSS"), ("CREDITIMPLOSSEPROFIT", "CREDITIMPLOSSE")]
    else:
        choices = [
            ("ASSET_IMPAIRMENT_INCOME", "ASSET_IMPAIRMENT_LOSS"),
            ("CREDIT_IMPAIRMENT_INCOME", "CREDIT_IMPAIRMENT_LOSS"),
        ]
    amounts = []
    for gain, expense in choices:
        a, b = item_value(row, gain), item_value(row, expense)
        if np.isfinite(a) and np.isfinite(b) and not np.isclose(-a, b, atol=0.01):
            return np.nan
        if np.isfinite(a):
            amounts.append(-a)
        elif np.isfinite(b):
            amounts.append(b)
    return sum(amounts) if amounts else np.nan


def sina_tables():
    pool = sources()
    use = set(pool["G"] + pool["I"] + pool["S"])
    rows = []
    for code in sorted(set(universe().code)):
        symbol = code[-2:].lower() + code[:6]
        path = SEVEN / "data/raw/sina/fzb" / (symbol + ".gz")
        raw = json.loads(gzip.decompress(path.read_bytes()))["result"]["data"]
        for kind, doc in (
            ("bal", raw.get("report_list", {})),
            ("income", sina_income(code) if code in use else {}),
        ):
            for p, r in doc.items():
                if not re.fullmatch(r"20(?:1[2-9]|2[0-3])(?:0331|0630|0930|1231)", p):
                    continue
                if r.get("rCurrency") != "CNY" or r.get("rType") != "合并期末" or not r.get("publish_date"):
                    continue
                vals = {
                    i["item_field"]: i["item_value"]
                    for i in r["data"]
                    if i.get("item_field") and i.get("item_value") not in (None, "")
                }
                if kind == "bal":
                    data = {label: item_value(vals, keys[0]) for label, keys in BAL.items()}
                else:
                    data = {
                        "impairment": charges(vals, "sn"),
                        "operating_profit": item_value(vals, "PERPROFIT OPERPROFIT"),
                        "interest": item_value(vals, "INTERESTEXPENSE"),
                    }
                rows.append(dict(code=code, period=p, group=kind, notice=r["publish_date"], **data))
    f = pd.DataFrame(rows)
    for k in ["period", "notice"]:
        f[k] = pd.to_datetime(f[k], format="%Y%m%d", errors="coerce")
    return f.assign(available=f.notice, source="sn")


def east_tables():
    rows = []
    for kind, tag in [("BALANCE", "bal"), ("INCOME", "income")]:
        f = pd.concat(
            [pd.read_parquet(p) for p in sorted((LOCAL / "extra").glob("*" + kind + ".parquet"))],
            ignore_index=True,
        )
        part = pd.DataFrame(
            {
                "code": f.SECUCODE,
                "period": pd.to_datetime(f.REPORT_DATE),
                "notice": pd.to_datetime(f.NOTICE_DATE, errors="coerce"),
                "revised": pd.to_datetime(f.UPDATE_DATE, errors="coerce"),
            }
        )
        part["available"] = part[["notice", "revised"]].max(axis=1, skipna=False)
        if tag == "bal":
            for k, (_, v) in BAL.items():
                part[k] = pd.to_numeric(f[v], errors="coerce")
        else:
            part["operating_profit"] = f.OPERATE_PROFIT
            part["interest"] = f.FE_INTEREST_EXPENSE
            part["impairment"] = [charges(r, "em") for r in f.to_dict("records")]
        rows.append(part.loc[f.CURRENCY == "CNY"].assign(group=tag, source="em"))
    return pd.concat(rows, ignore_index=True)


def clean_portal():
    web = pd.read_parquet(FILING / "portal.parquet")
    web = web[web.period.ge("2012-01-01") & web.code.isin(universe().code)]
    extra = pd.concat([sina_tables(), east_tables()], ignore_index=True)
    extra = extra[(extra.period <= extra.notice) & (extra.notice <= extra.available)]
    key = KEY + ["source", "group"]
    if extra.duplicated(key).any() or web.duplicated(key).any():
        raise ValueError("同报告期多行，须先核实")
    addon = extra[extra.group.eq("bal")]
    web = web.merge(
        addon[key + ["available", *BAL]], on=key, how="left", validate="one_to_one", suffixes=("", "_ext")
    )
    # 新增披露项目只有在其自身和对照行均可见后才能参与。
    later = web.available_ext.notna() & (web.available_ext > web.available)
    # 旧快照的披露日保持原样，补充项目使用单独时钟。
    web.loc[web.available_ext.notna() & ~later, "available_ext"] = web.available
    combined = pd.concat([web, extra[extra.group.eq("income")]], ignore_index=True)
    return combined.sort_values(key).reset_index(drop=True)


def required(eligible):
    parts = []
    for label in ["q0", "q1", "q2", "q3", "fy1", "fy2", "fy3"]:
        n = int(label[-1])
        f = eligible[["code", "signal", "report"]].copy()
        f["period"] = (
            f.report - pd.DateOffset(years=n)
            if label.startswith("q")
            else pd.to_datetime((f.signal.dt.year - n).astype(str) + "-12-31")
        )
        parts.append(f.assign(tag=label).drop(columns="report"))
    result = pd.concat(parts, ignore_index=True)
    if result.duplicated(TIME).any():
        raise ValueError("时点请求重复")
    return result


def select_version(history, request, field):
    """只许使用严格早于信号日的最后一个带日期的历史版本。"""
    q = history[
        history.field.eq(field) & history.value.notna() & (history.published >= history.period)
    ].copy()
    q = q.drop_duplicates(KEY + ["published", "value"])
    if q.duplicated(KEY + ["published"]).any():
        raise ValueError(f"同一公告日存在不同版本 {field}")
    dates = request[TIME].copy()
    dates["position"] = np.arange(len(request))
    q["published"] = q.published.astype("datetime64[ns]")
    dates["signal"] = dates.signal.astype("datetime64[ns]")
    dates["period"] = dates.period.astype("datetime64[ns]")
    q["period"] = q.period.astype("datetime64[ns]")
    sorted_left = dates.sort_values("signal")
    joined = pd.merge_asof(
        sorted_left,
        q.sort_values("published"),
        left_on="signal",
        right_on="published",
        by=KEY,
        allow_exact_matches=False,
        direction="backward",
    ).sort_values("position")
    return joined[["value", "published"]].reset_index(drop=True)


def consensus(values, relaxed=False):
    """列顺序为第一、第二和可选第三来源。无法组成一致配对时不采纳分歧。"""
    x = np.asarray(values, dtype=float)
    if x.ndim != 2 or x.shape[1] < 2:
        raise ValueError("至少提供两个来源列")
    finite = np.isfinite(x)
    count = finite.sum(axis=1)
    v = np.full(len(x), np.nan)
    gap = np.full(len(x), np.nan)
    selected = np.zeros(len(x), bool)
    for i in range(x.shape[1] - 1):
        for j in range(i + 1, x.shape[1]):
            pair = finite[:, i] & finite[:, j]
            a, b = x[:, i], x[:, j]
            with np.errstate(invalid="ignore", divide="ignore"):
                g = np.where(a == 0, np.where(b == 0, 0.0, np.inf), np.abs(a - b) / np.abs(a))
            gap = np.fmax(gap, np.where(pair, g, np.nan))
            use = pair & ~selected & (g <= 0.01 + 1e-12)
            v[use] = a[use]
            selected |= use
    single = count == 1
    if relaxed:
        v[single] = np.where(finite, x, 0).sum(axis=1)[single]
    return v, count, gap, selected


def visible_records(web, req, group, origin):
    part = web[(web.group == group) & (web.source == origin)]
    keys = GROUPS[group]
    linked = req[TIME].merge(
        part[KEY + ["notice", "available", "available_ext", *keys]],
        on=KEY,
        how="left",
        validate="many_to_one",
    )
    valid = (
        (linked.period <= linked.notice)
        & (linked.notice <= linked.available)
        & (linked.available < linked.signal)
    )
    dates = linked.available.where(valid)
    out = linked[keys].where(valid, axis=0)
    if group == "bal":
        ok = valid & (linked.available_ext < linked.signal)
        out.loc[~ok, list(BAL)] = np.nan
        dates = dates.where(~ok, linked.available_ext)
    return out, dates


def shares_at_period(events, req):
    """按期末已生效且在估值日前披露的最近股本还原每股数据，不以当前股数回推。"""
    rows = []
    for date, sub in req.groupby("signal"):
        visible = events[events.notice < date].sort_values("end")
        matched = pd.merge_asof(
            sub[TIME].sort_values("period"),
            visible,
            by="code",
            left_on="period",
            right_on="end",
            direction="backward",
        )
        rows.append(matched)
    return req[TIME].merge(pd.concat(rows, ignore_index=True), on=TIME, how="left", validate="one_to_one")


def share_history():
    import sys

    sys.path.insert(0, str(SEVEN))
    try:
        from feeds07 import share_history as previous_shares
        from selection07 import share_events

        return share_events(previous_shares(False))
    finally:
        sys.path.pop(0)


def audited_panel(web, history, req, events):
    """同时输出双源口径与允许单源的诊断，缺值和未解决冲突保持不可用。"""
    req = req.reset_index(drop=True)
    raw = {}
    stamps = {}
    cap = shares_at_period(events, req)
    stamps["cap", "available"] = cap.notice
    for source in ("em", "sn"):
        for group in GROUPS:
            vals, stamp = visible_records(web, req, group, source)
            stamps[(source, group)] = stamp
            for k in vals:
                raw[k, source] = vals[k].to_numpy(float)
    # 摘要和现金流量表同属新浪，只算一次。只有摘要可用时补入其当期值。
    raw["ocf", "sn"] = np.where(np.isfinite(raw["ocf", "sn"]), raw["ocf", "sn"], raw["operating", "sn"])
    for k, field in [("sales", "total_revenue_ps"), ("core", "profit_dedt"), ("ocf", "ocfps")]:
        alt = select_version(history, req, field)
        stamps[("ts", k)] = alt.published
        raw[k, "ts"] = alt.value.to_numpy(float)
    primary = req.copy()
    loose = req.copy()
    quality = []
    book = {}
    for k in [a for keys in GROUPS.values() for a in keys if a != "operating"]:
        cols = [raw[k, s] for s in ("em", "sn")]
        if (k, "ts") in raw:
            # 财务快照给出的每股营收、每股经营现金流与当期报表股数相乘。
            ts = raw[k, "ts"]
            if k in ("sales", "ocf"):
                # 一些年报的资产负债表已被日后版本替换。只用当时披露的股本序列验算总额。
                ts = ts * cap.shares.to_numpy(float)
            cols.append(ts)
        vec = np.column_stack(cols)
        hard, count, spread, ok = consensus(vec)
        broad, _, _, _ = consensus(vec, True)
        book[k] = hard
        primary[k] = hard
        loose[k] = broad
        identity = req[TIME + ["tag"]].copy()
        quality.append(
            identity.assign(
                field=k,
                em=cols[0],
                sn=cols[1],
                ts=cols[2] if len(cols) == 3 else np.nan,
                sources=count,
                accepted=ok,
                max_gap=spread,
            )
        )
    last = pd.DataFrame(stamps).max(axis=1)
    if not (last.isna() | (last < req.signal)).all():
        raise ValueError("财报可见时间错误")
    detail = pd.concat(quality, ignore_index=True)
    for f in [primary, loose]:
        f["last"] = last
        f["current"] = pd.DataFrame({k: v for k, v in stamps.items() if k[1] == "income"}).max(axis=1)
    return primary, loose, detail


def summarise(detail):
    problems = detail.max_gap.gt(0.01 + 1e-12)
    big = detail.max_gap.gt(0.05 + 1e-12)
    encoded = detail.assign(
        lone=detail.sources.eq(1),
        missing=detail.sources.eq(0),
        gap=problems,
        major=big,
        rejected=problems & ~detail.accepted,
        third=problems & detail.accepted,
    )
    return (
        encoded.groupby("field", sort=True)
        .agg(
            rows=("field", "size"),
            dual=("accepted", "sum"),
            single=("lone", "sum"),
            missing=("missing", "sum"),
            conflict=("gap", "sum"),
            major=("major", "sum"),
            paired_despite_gap=("third", "sum"),
            excluded=("rejected", "sum"),
        )
        .reset_index()
    )


def prepare_accounts(web):
    order = required(universe())
    hist = pd.read_parquet(FILING / "financial.parquet")
    one, two, detail = audited_panel(web, hist, order, share_history())
    detail.to_parquet(LOCAL / "field_audit.parquet", index=False)
    summaries = summarise(detail)
    summaries.to_csv(LOCAL / "crosscheck.csv", encoding="utf-8-sig", index=False)
    for label, frame in [("paired", one), ("expanded", two)]:
        frame.to_parquet(LOCAL / (label + ".parquet"), index=False)
    return one, two, summaries
