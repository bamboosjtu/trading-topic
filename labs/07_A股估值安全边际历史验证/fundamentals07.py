"""分离门户历史版本、公告时点与财务算法，保留原字段及差异。"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import NamedTuple

import numpy as np
import pandas as pd
from feeds07 import collect_filings, sina_report

# 三类报表互相独立地检查披露日。
EM = {
    "main": {
        "sales": "TOTALOPERATEREVE",
        "income": "PARENTNETPROFIT",
        "core": "KCFJCXSYJLR",
        "roe": "ROEJQ",
        "bps": "BPS",
        "ocfps": "MGJYXJJE",
    },
    "bal": {
        "parent": "TOTAL_PARENT_EQUITY",
        "other": "OTHER_EQUITY_TOOL",
        "ar": "ACCOUNTS_RECE",
        "inventory": "INVENTORY",
        "advance": "CONTRACT_LIAB",
        "short": "SHORT_LOAN",
        "long": "LONG_LOAN",
        "currency": "MONETARYFUNDS",
        "loans": "LOAN_ADVANCE",
        "face": "SHARE_CAPITAL",
    },
    "cf": {"ocf": "NETCASH_OPERATE", "capex": "CONSTRUCT_LONG_ASSET"},
}
SN = {
    "sales": "BIZTOTINCO BIZINCO",
    "income": "PARENETP NETPARECOMPPROF NETPARESHARPROF",
    "core": "NPCUT",
    "roe": "ROEWEIGHTED",
    "bps": "NAPS",
    "ocfps": "OPNCFPS",
    "operating": "MANANETR",
    "parent": "PARESHARRIGH PARECOMPSHARRIGHT PARECOMPTOTEQUI",
    "other": "OTHEQUIN",
    "ar": "ACCORECE",
    "inventory": "INVE",
    "advance": "CONTRACTLIAB",
    "short": "SHORTTERMBORR",
    "long": "LONGBORR",
    "currency": "CURFDS",
    "loans": "FINCOSTSPAIDCASH LENDANDLOAN",
    "face": "PAIDINCAPI CAPISTOCK",
    "ocf": "MANANETR",
    "capex": "ACQUASSETCASH",
}


def parse_sina(rows, code, source):
    group = {"gjzb": "main", "fzb": "bal", "llb": "cf"}[source]
    keys = list(EM[group]) + (["operating"] if group == "main" else [])
    records = []
    for p, r in rows.items():
        if not ("20100101" <= p <= "20230930" and re.fullmatch(r"\d{4}(0331|0630|0930|1231)", p)):
            continue
        if r.get("rCurrency") != "CNY" or r.get("rType") != "合并期末" or not r.get("publish_date"):
            continue
        fields = {
            x["item_field"]: float(x["item_value"])
            for x in r["data"][: 14 if group == "main" else None]
            if x.get("item_value") not in ("", None) and x.get("item_field")
        }
        values = {}
        for k in keys:
            found = [fields[name] for name in SN[k].split() if name in fields]
            values[k] = found[0] if found else np.nan
        records.append(
            dict(
                code=code,
                period=p,
                group=group,
                source="sn",
                notice=r["publish_date"],
                available=r["publish_date"],
                **values,
            )
        )
    return records


def sino(codes, online=False, kinds=("gjzb", "fzb", "llb")):
    rows = []
    for kind in kinds:
        for code in sorted(set(codes)):
            rows.extend(parse_sina(sina_report(code, kind, online), code, kind))
    df = pd.DataFrame(rows)
    for c in ["period", "notice", "available"]:
        df[c] = pd.to_datetime(df[c], format="%Y%m%d", errors="coerce")
    return df


def east(codes, online=False):
    reports, errors = collect_filings(codes, online)
    pieces = []
    for (code, key), df in reports.items():
        group = {"main": "main", "cash": "cf"}.get(key, "bal")
        f = pd.DataFrame(
            {
                "code": code,
                "group": group,
                "source": "em",
                "period": pd.to_datetime(df.REPORT_DATE),
                "notice": pd.to_datetime(df.NOTICE_DATE),
            }
        )
        dates = pd.to_datetime(df.UPDATE_DATE, errors="coerce")
        f["available"] = f.notice.where(f.notice >= dates, dates)
        f["available"] = f.available.where(f.notice.notna() & dates.notna())
        for k, name in EM[group].items():
            f[k] = pd.to_numeric(df[name], errors="coerce") if name in df else np.nan
        pieces.append(f.loc[df.CURRENCY.eq("CNY")])
    return pd.concat(pieces, ignore_index=True), errors


def validate_panel(raw):
    k = ["code", "period", "group", "source"]
    if raw.duplicated(k).any():
        raise ValueError("同一来源同一报告存在未处理的多版本")
    # 对日期错误的原始记录不作修复，用审计表披露。
    valid = (
        raw.available.notna()
        & raw.notice.notna()
        & (raw.available >= raw.notice)
        & (raw.notice >= raw.period)
    )
    return raw[valid].sort_values(k).reset_index(drop=True), raw[~valid].copy()


def historical_pit(raw):
    """键为证券、报告期、字段。每个键保留全部可见版本。"""
    result = defaultdict(list)
    for r in raw.sort_values("published").itertuples(index=False):
        if pd.notna(r.published) and r.period <= r.published:
            result[r.code, r.period, r.field].append((r.published, r.value))
    return result


def lookup(versions, signal):
    for date, num in reversed(versions):
        if date < signal and np.isfinite(num):
            return num, date
    return np.nan, pd.NaT


def relative_gap(first, second):
    if not np.isfinite([first, second]).all():
        return np.nan
    if first == 0:
        return 0.0 if second == 0 else np.inf
    return abs(first - second) / abs(first)


def pair(x, y, eps=0.01):
    if not (np.isfinite(x) and np.isfinite(y)):
        return False
    if x == 0:
        return y == 0
    return abs(x - y) <= abs(x) * eps + 1e-12


class Observation(NamedTuple):
    amount: float
    quality: str
    published: object
    gap: float


def consensus(entries):
    """输入只含时点前的候选。两路相符优先。未解决分歧不得作为数值进入模型。"""
    vals = [(v, d) for v, d in entries if np.isfinite(v)]
    if not vals:
        return Observation(np.nan, "缺失", pd.NaT, np.nan)
    if len(vals) == 1:
        return Observation(vals[0][0], "单源", vals[0][1], np.nan)
    for i, (a, d1) in enumerate(vals[:-1]):
        for b, d2 in vals[i + 1 :]:
            if pair(a, b):
                return Observation(a, "一致", max(d1, d2), relative_gap(a, b))
    gap = max(relative_gap(vals[0][0], v) for v, _ in vals[1:])
    return Observation(np.nan, "重大分歧" if gap > 0.05 else "分歧", max(d for _, d in vals), gap)


class Reports:
    """只暴露观察日前的值。已被门户较晚修订的旧报表不能按原始公告日回填。"""

    def __init__(self, portal, pit):
        self.web = {(r.code, r.period, r.group, r.source): r for r in portal.itertuples(index=False)}
        self.pit = historical_pit(pit)
        self.memo = {}

    def point(self, code, period, signal):
        args = (code, period, signal)
        if args in self.memo:
            return self.memo[args]
        visible = {}
        for group in EM:
            for src in ("sn", "em"):
                r = self.web.get((code, period, group, src))
                if r is not None and period <= r.notice <= r.available < signal:
                    visible[group, src] = r

        def sources(group, key):
            return [(getattr(r, key, np.nan), r.available) for (g, _), r in visible.items() if group == g]

        def ts(field):
            return lookup(self.pit.get((code, period, field), ()), signal)

        def m(key, alias=None):
            items = sources("main", key)
            if alias:
                items.append(ts(alias))
            return consensus(items)

        result = {
            k: m(k, alias)
            for k, alias in [
                ("sales", None),
                ("income", None),
                ("core", "profit_dedt"),
                ("roe", "roe_waa"),
                ("bps", "bps"),
                ("ocfps", "ocfps"),
            ]
        }
        for key in EM["bal"]:
            result[key] = consensus(sources("bal", key))
        # 两张完整表中均无其他权益工具时才视为零。单源时另以每股净资产核验。
        if result["other"].quality == "缺失" and result["parent"].amount > 0:
            n = sum(g == "bal" for g, _ in visible)
            result["other"] = Observation(
                0.0, "均未单列" if n == 2 else "单源", result["parent"].published, 0.0
            )
        result["ocf"] = consensus(sources("cf", "ocf"))
        # 摘要、现金流量表如均来自新浪，只算一路。
        if result["ocf"].quality == "缺失":
            result["ocf"] = consensus(sources("main", "operating"))
        result["capex"] = consensus(sources("cf", "capex"))
        result["roe_dt"] = consensus([ts("roe_dt")])
        if any(r.published >= signal for r in result.values() if pd.notna(r.published)):
            raise ValueError("使用了当日或未来报表")
        self.memo[args] = result
        return result
