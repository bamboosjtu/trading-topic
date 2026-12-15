"""当时可得的经济数据。先按发布批次解析，再按观察日筛选。"""

from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd
from archives07 import HOME
from feeds07 import cached
from lxml import html

FIELDS = {
    "output": {
        "工业产出": "规模以上工业增加值",
        "制造产出": "制造业",
        "电子产出": "计算机、通信和其他电子设备制造业",
        "设备产出": "通用设备制造业",
        "电气产出": "电气机械和器材制造业",
        "专用设备": "专用设备制造业",
        "汽车产出": "汽车制造业",
        "运输设备": "铁路、船舶、航空航天和其他运输设备制造业",
        "食品产出": "食品制造业",
        "医药产出": "医药制造业",
        "发电量": "规模以上工业发电量(亿千瓦时)",
        "新能源车": "新能源汽车(万辆)",
        "钢材产量": "钢材(万吨)",
        "光伏电池": "太阳能电池(光伏电池)(万千瓦)",
        "集成电路": "集成电路(亿块)",
        "有色产量": "十种有色金属(万吨)",
        "水泥产量": "水泥(万吨)",
    },
    "retail": {
        "商品零售": "商品零售额",
        "通讯零售": "通讯器材类",
        "汽车零售": "汽车类",
        "家电零售": "家用电器和音像器材类",
        "家具零售": "家具类",
        "餐饮收入": "餐饮收入",
        "烟酒零售": "烟酒类",
        "食品零售": "粮油、食品类",
        "医药零售": "中西药品类",
    },
    "property": {
        "商品房销量": "新建商品房销售面积(万平方米)",
        "竣工面积": "房屋竣工面积(万平方米)",
        "开工面积": "房屋新开工面积(万平方米)",
        "房企资金": "房地产开发企业本年到位资金(亿元)",
    },
    "ppi": {
        "总体出厂": "一、工业生产者出厂价格",
        "总体购进": "二、工业生产者购进价格",
        "能源购进": "燃料、动力类",
        "黑色购进": "黑色金属材料类",
        "有色购进": "有色金属材料及电线类",
        "化工购进": "化工原料类",
        "建材购进": "建筑材料及非金属类",
        "农副购进": "农副产品类",
        "零件购进": "其他工业原材料及半成品类",
        "生活资料": "生活资料",
        "耐用消费": "耐用消费品",
        "钢铁出厂": "黑色金属冶炼和压延加工业",
        "有色出厂": "有色金属冶炼和压延加工业",
        "有色开采": "有色金属矿采选业",
        "电子出厂": "计算机、通信和其他电子设备制造业",
        "汽车出厂": "汽车制造业",
        "设备出厂": "通用设备制造业",
        "医药出厂": "医药制造业",
        "化工出厂": "化学原料和化学制品制造业",
        "食品出厂": "食品制造业",
        "酒饮出厂": "酒、饮料和精制茶制造业",
        "建材出厂": "非金属矿物制品业",
        "煤炭出厂": "煤炭开采和洗选业",
        "油气出厂": "石油和天然气开采业",
        "燃料出厂": "石油、煤炭及其他燃料加工业",
        "电力出厂": "电力、热力生产和供应业",
        "燃气出厂": "燃气生产和供应业",
        "运输设备价": "铁路、船舶、航空航天和其他运输设备制造业",
    },
    "credit": {
        "贷款余额": "人民币贷款余额同比",
        "广义货币": "M2 余额同比",
        "回购利率": "质押式债券回购月加权平均利率",
    },
    "pmi": {
        "采购经理": "制造业 PMI",
        "新订单": "新订单",
        "出口订单": "新出口订单",
        "产成品库存": "产成品库存",
    },
}

ALIAS = {
    "规模以上工业增加值": r"(一、)?规模以上工业增加值",
    "规模以上工业发电量(亿千瓦时)": r"(规模以上工业)?发电量.*",
    "新建商品房销售面积(万平方米)": r"(新建)?商品房销售面积.*",
    "商品零售额": r"商品零售额?",
    "通讯器材类": r"通讯器材类?",
    "汽车类": r"汽车类?",
    "家具类": r"家具类?",
    "家用电器和音像器材类": r"家用电器和音像器材类?",
    "房地产开发企业本年到位资金(亿元)": r"房地产开发企业(本年)?到位资金.*",
    "房屋新开工面积(万平方米)": r"房屋新开工面积.*",
    "房屋竣工面积(万平方米)": r"房屋竣工面积.*",
    "燃料、动力类": r"燃料、?动力类",
    "烟酒类": r"烟酒类?",
    "太阳能电池(光伏电池)(万千瓦)": r"太阳能电池.*",
    "其他工业原材料及半成品类": r"其[他它]工业原材料及半成品类",
    "中西药品类": r"中西药品类?",
    "酒、饮料和精制茶制造业": r"酒、饮料[和及]精制茶制造业",
    "石油、煤炭及其他燃料加工业": r"(石油、煤炭及其他燃料加工业|石油加工、炼焦和核燃料加工业)",
}


def clean(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).replace("−", "-")


def parse(buf, kind, period, published):
    doc = html.fromstring(buf.decode("utf-8-sig"))
    body = clean(doc.text_content())
    if not any(
        pd.Timestamp(published).strftime(fmt) in body for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日")
    ):
        raise ValueError(f"公告日期无法核对 {period} {kind}")
    if kind == "credit":
        expressions = {
            "贷款余额": r"人民币贷款余额为?[\d.]+万亿元,?同比增长([\d.]+)%",
            "广义货币": r"广义货币\(M2\)余额为?[\d.]+万亿元,?同比增长([\d.]+)%",
            "回购利率": r"质押式(?:债券)?回购(?:月)?加权平均利率(?:均)?(?:为)?([\d.]+)%",
        }
        return {name: float(re.findall(pat, body, re.IGNORECASE)[-1]) for name, pat in expressions.items()}
    tables = [
        [
            [clean(c.text_content()) for c in tr.xpath("./td|./th")]
            for tr in t.xpath(".//tr")
            if tr.xpath("./td|./th")
        ]
        for t in doc.xpath("//table")[:2]
    ]
    if kind == "pmi":
        label = pd.Period(period, freq="M").strftime("%Y年%m月").replace("年0", "年")
        now = [next(r for r in t if r[0] == label) for t in tables]
        cols = next(r for r in tables[1][:6] if "新出口订单" in r)
        if not any("新订单" in r for r in tables[0][:5]) or len(now[0]) != 7:
            raise ValueError("采购经理表头变化")
        return {
            "采购经理": float(now[0][1]),
            "新订单": float(now[0][3]),
            "出口订单": float(now[1][cols.index("新出口订单")]),
            "产成品库存": float(now[1][cols.index("产成品库存")]),
        }
    data = {}
    rows = [r[1:] if r[0] == "" else r for r in tables[0]]
    for name, label in FIELDS[kind].items():
        rule = ALIAS.get(label, re.escape(label))
        found = [r for r in rows if len(r) >= 3 and re.fullmatch(rule, r[0].removeprefix("其中:"))]
        if len(found) > 1:
            raise ValueError(f"同名统计项 {period} {name}")
        if found:
            s = found[0][-1 if kind == "property" else 2].strip("%")
            if re.fullmatch(r"[-+]?\d+(\.\d+)?", s):
                data[name] = float(s)
    return data


def observations(online=False):
    links = pd.read_csv(HOME / "publications.tsv", sep="\t", dtype=str)
    if links.duplicated(["series", "period"]).any() or links.url.duplicated().any():
        raise ValueError("发布批次不唯一")
    rows = []
    for r in links.itertuples(index=False):
        if not (
            r.url.startswith(("https://www.stats.gov.cn/", "https://www.pbc.gov.cn/"))
            and r.period <= r.published
        ):
            raise ValueError("非公开统计机关稿件或日期非法")
        buf = cached(f"macro/{r.series}-{r.period}", r.url, kind="html", online=online)
        values = parse(buf, r.series, r.period, r.published)
        for field in FIELDS[r.series]:
            rows.append((r.series, r.period, r.published, field, values.get(field, np.nan)))
    return pd.DataFrame(rows, columns=["series", "period", "published", "field", "value"])


def available(raw, date):
    """限制在观测日之前。表项未披露时停用该项，不用后来的水平补值。"""
    date = str(pd.Timestamp(date).date())
    selected = raw.loc[raw.published < date].sort_values(["field", "period"]).groupby("field").tail(6)
    stats = []
    for key, g in selected.groupby("field"):
        if len(g) != 6 or g.period.nunique() != 6 or not g.published.is_monotonic_increasing:
            raise ValueError(f"公告窗口不足 {date} {key}")
        periods = pd.period_range(g.period.iloc[0], g.period.iloc[-1], freq="M")
        if g.series.iloc[0] in ("property", "retail", "output"):
            periods = periods[periods.month != 1]
        if list(periods.astype(str)) != g.period.to_list():
            raise ValueError("统计期断档")
        vals = g.value.to_numpy()
        delta = vals[3:].mean() - vals[:3].mean()
        stats.append((date, key, g.period.iloc[0], g.period.iloc[-1], g.published.iloc[-1], delta))
    return pd.DataFrame(stats, columns=["date", "field", "first", "last", "published", "change"])
