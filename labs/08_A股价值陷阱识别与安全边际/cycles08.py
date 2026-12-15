"""入场前的行业供需数据。只在重建指标时读取同属 Labs 的 07 历史发布存档。"""

from __future__ import annotations

import gzip
import re
import sys
import unicodedata

import numpy as np
import pandas as pd
from base08 import SEVEN, previous, sha
from lxml import html

# 需求、供给、出厂价。行业特殊行的第三项为资金同比或回购利率。
ROUTE = {
    "银行": ("贷款余额", "广义货币", "回购利率"),
    "非银金融": ("广义货币", "贷款余额", "回购利率"),
    "房地产": ("商品房销量", "待售面积", "房企资金"),
    "建筑装饰": ("开工面积", "水泥产量", "建材出厂"),
    "建筑材料": ("装潢零售", "水泥产量", "建材出厂"),
    "钢铁": ("开工面积", "钢材产量", "钢铁出厂"),
    "煤炭": ("火电量", "原煤产量", "煤炭出厂"),
    "有色金属": ("电气产出", "有色产量", "有色出厂"),
    "基础化工": ("制造产出", "化工产出", "化工出厂"),
    "石油石化": ("石油零售", "炼油量", "燃料出厂"),
    "公用事业": ("工业产出", "发电量", "电力出厂"),
    "交通运输": ("工业产出", "运输设备", "运输设备价"),
    "汽车": ("汽车零售", "汽车产量", "汽车出厂"),
    "家用电器": ("家电零售", "电气产出", "耐用消费"),
    "食品饮料": ("食品零售", "食品产出", "食品出厂"),
    "农林牧渔": ("食品零售", "农副加工", "食品出厂"),
    "医药生物": ("医药零售", "医药产出", "医药出厂"),
    "电力设备": ("工业产出", "电气产出", "设备出厂"),
    "电子": ("通讯零售", "电子产出", "电子出厂"),
    "通信": ("通讯零售", "手机产量", "电子出厂"),
    "计算机": ("文办零售", "电脑产量", "电子出厂"),
    "机械设备": ("制造产出", "设备产出", "设备出厂"),
    "国防军工": ("工业产出", "运输设备", "运输设备价"),
    "轻工制造": ("家具零售", "制造产出", "耐用消费"),
    "商贸零售": ("商品零售", "制造产出", "生活资料"),
    "纺织服饰": ("服饰零售", "纺织产出", "生活资料"),
    "美容护理": ("化妆零售", "制造产出", "生活资料"),
    "社会服务": ("餐饮收入", "食品产出", "生活资料"),
    "传媒": ("商品零售", "制造产出", "生活资料"),
    "环保": ("制造产出", "专用设备", "设备出厂"),
    "综合": ("商品零售", "工业产出", "总体出厂"),
}

ADDED = {
    "output": {
        "原煤产量": r"原煤\(万吨\)",
        "炼油量": r"原油加工量\(万吨\)",
        "汽车产量": r"汽车\(万辆\)",
        "火电量": r"火力发电量.*",
        "化工产出": r"化学原料和化学制品制造业",
        "农副加工": r"农副食品加工业",
        "纺织产出": r"纺织业",
        "手机产量": r"移动通信手持机.*",
        "电脑产量": r"微型计算机设备.*",
    },
    "retail": {
        "石油零售": r"石油及制品类?",
        "装潢零售": r"建筑及装潢材料类?",
        "文办零售": r"文化办公用品类?",
        "服饰零售": r"服装、?鞋帽、针纺织品类?",
        "化妆零售": r"化妆品类?",
    },
}


def added_values(buf, kind):
    root = html.fromstring(buf.decode("utf-8-sig"))
    result = dict.fromkeys(ADDED[kind], np.nan)
    for row in root.xpath("//table")[0].xpath(".//tr"):
        parts = [
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", c.text_content()))
            for c in row.xpath("./th|./td")
        ]
        if parts and not parts[0]:
            parts = parts[1:]
        if len(parts) < 3:
            continue
        for field, expr in ADDED[kind].items():
            if re.fullmatch(expr, parts[0]):
                if np.isfinite(result[field]):
                    raise ValueError("产销指标不唯一 " + field)
                raw = parts[2].replace("−", "-").strip("%")
                if re.fullmatch(r"[-+]?\d+(\.\d+)?", raw):
                    result[field] = float(raw)
    return result


def stock_growth(body):
    root = html.fromstring(body.decode("utf-8-sig"))
    values = set()
    for row in root.xpath("//table//tr"):
        parts = [
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", c.text_content()))
            for c in row.xpath("./th|./td")
        ]
        if len(parts) >= 3 and re.fullmatch(r"(新建)?商品房待售面积.*", parts[0]):
            try:
                values.add(float(parts[-1].replace("−", "-").strip("%")))
            except ValueError:
                continue
    if len(values) != 1:
        raise ValueError("待售面积同比列不唯一")
    return values.pop()


def observations():
    catalogue = SEVEN / "publications.tsv"
    if (
        sha(catalogue.read_text(encoding="utf8").encode("utf8"))
        != "804d5ecaefbc08b85aa523d2d96b713be3c6815ed7ab65410cd58f313929c41a"
    ):
        raise ValueError("经济发布目录变更")
    sys.path.insert(0, str(SEVEN))
    try:
        import economy07

        f = economy07.observations(False)
    finally:
        sys.path.pop(0)
    more = []
    for r in pd.read_csv(catalogue, sep="\t").query("series=='property'").itertuples():
        raw = SEVEN / "data/raw/macro" / ("property-" + r.period + ".gz")
        more.append(
            (r.series, r.period, r.published, "待售面积", stock_growth(gzip.decompress(raw.read_bytes())))
        )
    for r in pd.read_csv(catalogue, sep="\t").itertuples():
        if r.series not in ADDED:
            continue
        buf = gzip.decompress((SEVEN / "data/raw/macro" / (r.series + "-" + r.period + ".gz")).read_bytes())
        for name, value in added_values(buf, r.series).items():
            more.append((r.series, r.period, r.published, name, value))
    f = pd.concat([f, pd.DataFrame(more, columns=f.columns)], ignore_index=True)
    f["published"] = pd.to_datetime(f.published)
    if f.duplicated(["period", "field"]).any():
        raise ValueError("经济指标重复")
    return f


def window(monthly, day):
    f = monthly[monthly.published < day].sort_values("period").groupby("field", sort=True).tail(6)
    result = {}
    for k, g in f.groupby("field"):
        if not (len(g) == 6 and g.period.nunique() == 6 and g.published.is_monotonic_increasing):
            raise ValueError("经济时钟不连续 " + k)
        a = g.value.to_numpy(dtype=float)
        result[k] = (a[3:].mean(), a[3:].mean() - a[:3].mean(), g.published.max(), g.period.iloc[-1])
    return result


def signals(monthly, days):
    original = previous("economic").set_index(["date", "field"])
    rows = []
    for d in sorted(days):
        obs = window(monthly, d)
        for k, (_, diff, pub, month) in obs.items():
            if k == "待售面积" or any(k in group for group in ADDED.values()):
                continue
            check = original.loc[(d, k)]
            if (
                not np.isclose(check.change, diff, equal_nan=True)
                or pub != check.published
                or month != check["last"]
            ):
                raise ValueError(f"与 Lab 07 的宏观时钟有差异 {d} {k}")
        for sector, route in ROUTE.items():
            vals = [obs[k] for k in route]
            rec = {"signal": d, "sector": sector, "macro_asof": max(x[2] for x in vals)}
            for label, pair in zip(["demand", "supply", "price"], vals, strict=True):
                rec[label] = pair[0]
                rec[label + "_change"] = pair[1]
                rec[label + "_month"] = pair[3]
            rows.append(rec)
    return pd.DataFrame(rows)
