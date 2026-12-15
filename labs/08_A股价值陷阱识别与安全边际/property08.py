"""看过 2021 年漏判后的地产压力分析。结果只在补充表使用，不改变主决策。"""

from __future__ import annotations

import gzip
import re
import unicodedata

import numpy as np
import pandas as pd
from base08 import SEVEN
from book08 import equal, peer_weights
from cycles08 import stock_growth
from lxml import html

NAMES = {
    "raw": "仅过安全边际",
    "keep": "两类预警后",
    "credit": "单期信贷与积压",
    "burden": "单期且重负担",
    "two": "连续两期且重负担",
    "three": "连续三期且重负担",
    "mean": "三期均值且重负担",
    "none": "全部去地产",
}


def developer_credit(buf):
    doc = html.fromstring(buf.decode("utf8"))
    values = []
    for row in doc.xpath("//table")[0].xpath(".//tr"):
        cols = [
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", td.text_content()))
            for td in row.xpath("./td|./th")
        ]
        if cols and cols[0] == "":
            cols = cols[1:]
        if len(cols) >= 3 and re.fullmatch(r"(?:其中:)?国内贷款(?:\(亿元\))?", cols[0]):
            values.append(float(cols[-1].strip("%").replace("−", "-")))
    if len(values) != 1:
        raise ValueError("境内贷款项目不唯一")
    return values[0]


def property_source():
    df = pd.read_csv(SEVEN / "publications.tsv", sep="\t").query("series=='property'")
    rows = []
    for q in df.itertuples():
        body = gzip.decompress((SEVEN / f"data/raw/macro/property-{q.period}.gz").read_bytes())
        rows.append(
            {
                "period": q.period,
                "published": pd.Timestamp(q.published),
                "url": q.url,
                "credit": developer_credit(body),
                "inventory": stock_growth(body),
            }
        )
    return pd.DataFrame(rows)


def current_window(series, date):
    z = series[series.published < date].sort_values("period").tail(3)
    if len(z) != 3 or not z.published.is_monotonic_increasing or z.period.nunique() != 3:
        raise ValueError("房地产压力观察有缺口")
    red = z.credit.lt(0) & z.inventory.gt(0)
    last = z.iloc[-1]
    return {
        "signal": date,
        "month_key": last.period,
        "released": last.published,
        "url": last.url,
        "credit": last.credit,
        "inventory": last.inventory,
        "flag": bool(red.iloc[-1]),
        "two": bool(red.tail(2).all()),
        "three": bool(red.all()),
        "mean_flag": bool(z.credit.mean() < 0 and z.inventory.mean() > 0),
    }


def scenarios(orders, series):
    trials = []
    diagnostic = []
    for p in orders:
        if p.signal.month != 9:
            continue
        x = p.universe
        sx = current_window(series, p.signal)
        isdev = x.sector.eq("房地产").to_numpy()
        loaded = (x.other_ratio.ge(1) | x.net_debt.ge(1)).to_numpy()
        mask = p.weights.loc["keep"].gt(0).to_numpy()
        before = p.weights.loc["base"].gt(0).to_numpy()
        cases = {
            "raw": before,
            "keep": mask,
            "credit": mask & ~(isdev & sx["flag"]),
            "burden": mask & ~(isdev & loaded & sx["flag"]),
            "two": mask & ~(isdev & loaded & sx["two"]),
            "three": mask & ~(isdev & loaded & sx["three"]),
            "mean": mask & ~(isdev & loaded & sx["mean_flag"]),
            "none": mask & ~isdev,
        }
        for name, keep in cases.items():
            w = equal(keep)
            peer = peer_weights(x.sector.to_numpy(str), x.pb.to_numpy(float), x.code.to_numpy(str), keep)
            trials.append((p.signal, p.cut, name, x.code.to_numpy(), w, peer))
        if p.cut == 20:
            view = x.loc[isdev, ["signal", "code"]].copy()
            view["alarm"] = loaded[isdev] & sx["flag"]
            view["industry"] = sx["flag"]
            diagnostic.append(view)
    return trials, pd.concat(diagnostic, ignore_index=True)


def follow_property(scenarios_in, future):
    trials, diagnostic = scenarios_in
    by_date = {}
    for (d, h), f in future.loc[future.signal.dt.month == 9].groupby(["signal", "years"]):
        by_date.setdefault(d, {})[h] = f.set_index("code")
    stats = []
    for date, cut, name, codes, w, peer in trials:
        for h, s in by_date[date].items():
            f = s.loc[codes]
            record = {"signal": date, "years": h, "cut": cut, "test": name, "n": int((w > 0).sum())}
            for prefix, z in [("", w), ("pb_", peer)]:
                total = 1 + (f.terminal.to_numpy() - 1) @ z
                record[prefix + "annual"] = total ** (1 / h) - 1
                record[prefix + "events"] = int((f.risk.to_numpy() & (z > 0)).sum())
                record[prefix + "risk"] = z @ f.risk.to_numpy(float)
            stats.append(record)
    raw = pd.DataFrame(stats)
    table = (
        raw.groupby(["cut", "years", "test"], sort=False)
        .agg(
            n=("n", "sum"),
            annual=("annual", "mean"),
            risk=("risk", "mean"),
            events=("events", "sum"),
            pb_annual=("pb_annual", "mean"),
            pb_events=("pb_events", "sum"),
            pb_risk=("pb_risk", "mean"),
        )
        .reset_index()
    )
    z = diagnostic.merge(future, on=["signal", "code"], validate="one_to_many")
    z["section"] = np.where(z.signal.dt.year < 2021, "截至2020", "2021起")
    z["caught"] = z.risk & z.alarm
    z["profitable"] = z.terminal.gt(1) & z.alarm
    all_dev = (
        z.groupby(["years", "section"])
        .agg(
            n=("code", "size"),
            companies=("code", "nunique"),
            events=("risk", "sum"),
            industry=("industry", "sum"),
            warnings=("alarm", "sum"),
            identified=("caught", "sum"),
            up=("profitable", "sum"),
        )
        .reset_index()
    )
    return table, all_dev
