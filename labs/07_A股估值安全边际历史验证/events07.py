"""证券退出与现金分配。公司行动只用于持有后的财富路径，不参与估值。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from feeds07 import cash_page, distributions
from history07 import END
from lxml import html


@dataclass(frozen=True)
class Event:
    date: str
    instrument: str
    ratio: float
    name: str
    source: str


# 日期是新增股份可以流通的日期。转换保留分数股，不模拟个别账户尾差。
SWAPS = {
    "000024.SZ": Event(
        "2015-12-30",
        "001979.SZ",
        1.6008,
        "招商地产 → 招商蛇口",
        "https://static.cninfo.com.cn/finalpage/2015-09-18/1201609797.PDF#page=30",
    ),
    "601299.SH": Event(
        "2015-06-08",
        "601766.SH",
        1.10,
        "中国北车 → 中国中车",
        "https://static.cninfo.com.cn/finalpage/2017-04-12/1203282928.PDF#page=8",
    ),
    "600005.SH": Event(
        "2017-02-27",
        "600019.SH",
        0.56,
        "武钢股份 → 宝钢股份",
        "https://static.cninfo.com.cn/finalpage/2018-04-19/1204659808.PDF#page=11",
    ),
    "600068.SH": Event(
        "2021-09-28",
        "601868.SH",
        4.4337,
        "葛洲坝 → 中国能建",
        "https://static.cninfo.com.cn/finalpage/2021-09-27/1211161840.PDF#page=25",
    ),
    "002013.SZ": Event(
        "2023-04-19",
        "600372.SH",
        0.6647,
        "中航机电 → 中航电子",
        "https://static.cninfo.com.cn/finalpage/2023-04-14/1216405548.PDF",
    ),
    "600837.SH": Event(
        "2025-03-17",
        "601211.SH",
        0.62,
        "海通证券 → 国泰君安",
        "https://epaper.cs.com.cn/zgzqb/html/2025-03/14/nw.D110000zgzqb_20250314_2-A30.htm",
    ),
    "601989.SH": Event(
        "2025-09-16",
        "600150.SH",
        0.1339,
        "中国重工 → 中国船舶",
        "https://paper.cnstock.com/html/2025-09/12/content_2120240.htm",
    ),
}
# 可行权的公众股东假设按公告申报现金选择权。此项与强制注销清偿分开。
OPTIONS = {
    "600705.SH": Event(
        "2025-04-25",
        "CNY",
        3.54,
        "中航产融 · 假设行使现金选择权",
        "https://epaper.cs.com.cn/zgzqb/images/2025-04/15/B048/zqB04815.pdf#page=1",
    )
}
# 退市板块代码仅为确权线索，不以非连续转让的价格假设可全额退出。
UNCERTAIN = {
    "300104.SZ": Event(
        "2020-07-21", "400084", 0, "乐视网", "https://www.szse.cn/disclosure/notice/t20200727_580003.html"
    ),
    "002450.SZ": Event(
        "2021-05-31", "400102", 0, "康得新", "https://www.szse.cn/www/disclosure/notice/t20210603_586251.html"
    ),
    "600485.SH": Event(
        "2021-06-01",
        "400106",
        0,
        "信威集团",
        "https://static.sse.com.cn/disclosure/bond/announcement/company/c/new/2026-07-06/136418_20260706_WDZW.pdf#page=9",
    ),
    "000046.SZ": Event(
        "2024-02-07",
        "400205",
        0,
        "泛海控股",
        "https://static.cninfo.com.cn/finalpage/2024-02-07/1219111695.PDF",
    ),
    "600297.SH": Event(
        "2024-08-28",
        "400245",
        0,
        "广汇汽车",
        "https://static.cninfo.com.cn/finalpage/2024-08-22/1220939004.PDF",
    ),
    "000413.SZ": Event(
        "2024-10-11",
        "400254",
        0,
        "东旭光电",
        "https://www.citics.com/newsite/tzgg/ywgg/202410/t20241029_1192331.html",
    ),
    "600804.SH": Event(
        "2025-07-03",
        "400272",
        0,
        "鹏博士",
        "https://static.cninfo.com.cn/finalpage/2025-05-31/1223736891.PDF",
    ),
}


# 每股元。对照两路数据中各自的原值后，按公告合并支付或取公众股东档。
AWARDS = {
    ("300750.SZ", "2026-04-22"): (
        6.957,
        "https://static.cninfo.com.cn/finalpage/2026-07-25/1225441586.PDF#page=30",
    ),
    ("300760.SZ", "2025-05-29"): (1.97, "https://static.cninfo.com.cn/finalpage/2025-05-22/1223626414.PDF"),
    ("300760.SZ", "2026-05-28"): (1.56, "https://static.cninfo.com.cn/finalpage/2026-05-20/1225320390.PDF"),
    ("600900.SH", "2016-07-19"): (0.4, "https://static.cninfo.com.cn/finalpage/2016-07-13/1202468389.PDF"),
    ("600989.SH", "2021-05-20"): (
        0.32091,
        "https://epaper.cs.com.cn/zgzqb/images/2021-05/12/B038/zqB03812.pdf",
    ),
    ("600989.SH", "2022-05-12"): (0.321, "https://pdf.dfcfw.com/pdf/H2_AN202205041563491509_1.pdf"),
    ("600989.SH", "2022-12-27"): (
        0.1841,
        "https://epaper.cs.com.cn/zgzqb/html/2022-12/21/nw.D110000zgzqb_20221221_4-B041.htm",
    ),
    ("600989.SH", "2024-07-24"): (0.3158, "https://static.cninfo.com.cn/finalpage/2024-07-18/1220664182.PDF"),
    ("600989.SH", "2025-05-13"): (
        0.4598,
        "https://file.finance.sina.com.cn/211.154.219.97%3A9494/MRGG/CNSESH_STOCK/2025/2025-05-07/11090455.PDF",
    ),
    ("600989.SH", "2026-04-28"): (
        0.4921,
        "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12129204&stockid=600989",
    ),
    ("601966.SH", "2024-06-14"): (
        0.377,
        "https://epaper.cs.com.cn/zgzqb/html/2024-06/07/nw.D110000zgzqb_20240607_8-B035.htm",
    ),
    ("601966.SH", "2025-07-10"): (0.084, "https://static.cninfo.com.cn/finalpage/2025-07-03/1224067624.PDF"),
}


# 同一除息日的普通与特别分配，或两路平台都只列部分金额。
# 保存旧值以审查数据源修订。公告给的是税前合计，不能再加一次普通股息。
COMBINED = {
    ("002352.SZ", "2024-11-07"): (
        0.4,
        1.4,
        "https://static.cninfo.com.cn/finalpage/2024-10-31/1221573964.PDF#page=1",
    ),
    ("002709.SZ", "2026-04-29"): (
        0.2,
        0.3,
        "https://static.cninfo.com.cn/finalpage/2026-04-22/1225139214.PDF#page=2",
    ),
    ("300750.SZ", "2024-04-30"): (
        2.011,
        5.028,
        "https://disc.static.szse.cn/disc/disk03/finalpage/2024-04-23/288e9708-e287-4502-a4f5-91884119c5ac.PDF#page=1",
    ),
    ("600188.SH", "2021-07-23"): (
        0.6,
        1,
        "https://www1.hkexnews.hk/listedco/listconews/sehk/2021/0714/2021071400516_c.pdf#page=2",
    ),
    ("600188.SH", "2022-07-14"): (
        1.6,
        2,
        "https://static.cninfo.com.cn/finalpage/2022-07-08/1213984600.PDF#page=1",
    ),
    ("600188.SH", "2023-07-17"): (
        3.07,
        4.3,
        "https://static.cninfo.com.cn/finalpage/2023-07-10/1217254673.PDF#page=1",
    ),
    ("600600.SH", "2023-07-14"): (
        1.3,
        1.8,
        "https://static.cninfo.com.cn/finalpage/2025-03-31/1222962014.PDF#page=163",
    ),
    ("600803.SH", "2024-08-01"): (
        0.66,
        0.91,
        "https://static.cninfo.com.cn/finalpage/2024-07-26/1220731024.PDF#page=1",
    ),
    ("600803.SH", "2025-07-22"): (
        0.81,
        1.03,
        "https://static.cninfo.com.cn/finalpage/2025-07-16/1224176257.PDF#page=1",
    ),
    ("601088.SH", "2017-07-10"): (
        0.46,
        2.97,
        "https://static.cninfo.com.cn/finalpage/2017-07-03/1203675941.PDF#page=2",
    ),
    ("601318.SH", "2018-06-07"): (
        1,
        1.2,
        "https://static.cninfo.com.cn/finalpage/2018-05-31/1205017466.PDF#page=1",
    ),
    ("601601.SH", "2021-06-30"): (
        1.2,
        1.3,
        "https://www1.hkexnews.hk/listedco/listconews/sehk/2021/0621/2021062101127_c.pdf#page=2",
    ),
    ("601808.SH", "2022-06-17"): (
        0.02,
        0.15,
        "https://www.hkexnews.hk/listedco/listconews/sehk/2022/0610/2022061000728_c.pdf#page=2",
    ),
    ("601828.SH", "2023-07-24"): (
        0.034,
        0.08,
        "https://pdf.dfcfw.com/pdf/H2_AN202307171592348711_1.pdf#page=2",
    ),
    ("601898.SH", "2024-08-20"): (
        0.442,
        0.555,
        "https://www.hkexnews.hk/listedco/listconews/sehk/2024/0812/2024081200536_c.pdf#page=3",
    ),
    ("603259.SH", "2025-05-21"): (
        0.98169,
        1.33169,
        "https://www.hkexnews.hk/listedco/listconews/sehk/2025/0514/2025051400644_c.pdf#page=2",
    ),
}


# 公告分别列明公众股东实际收到的分配和除权公式使用的摊薄分配。
DIFFERENTIAL = {
    ("603858.SH", "2019-08-19"): (
        1.614,
        0.30,
        1.55,
        0.29,
        "https://epaper.cs.com.cn/zgzqb/html/2019-08/09/nw.D110000zgzqb_20190809_6-B004.htm",
    ),
}

# 重整转增中没有向原股东送股的部分。保留门户原始转增比例，避免误增个人账户。
NO_DISTRIBUTION = {
    ("600157.SH", "2020-12-29"): (
        0.788036,
        "https://static.cninfo.com.cn/finalpage/2020-12-23/1208965019.PDF#page=1",
    ),
    ("600221.SH", "2021-12-06"): (
        1.0,
        "https://static.cninfo.com.cn/finalpage/2022-08-03/1214212054.pdf#page=5",
    ),
}


def sina_distributions(codes, online=False):
    items = []
    for code in sorted(set(codes)):
        doc = html.fromstring(cash_page(code, online).decode("gb18030", "replace"))
        tables = doc.xpath('//table[@id="sharebonus_1"]')
        if len(tables) != 1:
            raise ValueError(f"分红页无法识别 {code}")
        for row in tables[0].xpath(".//tr"):
            a = [i.text_content().strip() for i in row.xpath("./td")]
            if len(a) >= 8 and a[4] == "实施" and "2013-09-01" <= a[5] <= END:
                items.append((code, a[5], float(a[3]) / 10, (float(a[1]) + float(a[2])) / 10))
    return pd.DataFrame(items, columns=["code", "date", "cash_sn", "stock_sn"])


def reconcile(sina, east):
    keys = ["code", "date"]
    one = sina.groupby(keys, as_index=False)[["cash_sn", "stock_sn"]].sum()
    em = east.loc[east.ASSIGN_PROGRESS == "实施分配"].copy()
    em["code"] = em.SECUCODE
    em["date"] = em.EX_DIVIDEND_DATE.str[:10]
    if em.duplicated(keys + ["REPORT_DATE"]).any():
        raise ValueError("东财同一报告期同一日期重复分红")
    em["cash_em"] = em.PRETAX_BONUS_RMB.fillna(0) / 10
    em["stock_em"] = em.BONUS_IT_RATIO.fillna(0) / 10
    two = em.groupby(keys, as_index=False)[["cash_em", "stock_em"]].sum()
    combined = one.merge(two, how="outer", on=keys, validate="one_to_one")
    for label in ("cash", "stock"):
        a, b = combined[label + "_sn"], combined[label + "_em"]
        ok = np.isclose(a, b, rtol=0.01, atol=0.00001)
        combined[label + "_quality"] = np.select([ok, a.isna() | b.isna()], ["一致", "单源"], default="分歧")
        combined[label] = a.combine_first(b)
    combined["verified"] = combined.cash_quality.eq("一致") & combined.stock_quality.eq("一致")
    combined["filing"] = ""
    for (code, date), (amount, url) in AWARDS.items():
        row = combined.code.eq(code) & combined.date.eq(date)
        if not row.any():
            continue
        a, b = combined.loc[row, ["cash_sn", "cash_em"]].values[0]
        if not any(abs(x - amount) < 1e-5 for x in (a, b, a + b)):
            raise ValueError(f"当期分红与公告不符 {code} {date}")
        combined.loc[row, "filing"] = url
        combined.loc[row, "cash"] = amount
        combined.loc[row, "verified"] = combined.loc[row, "stock_quality"].eq("一致")
    for (code, date), (partial, total, url) in COMBINED.items():
        row = combined.code.eq(code) & combined.date.eq(date)
        if not row.any():
            continue
        obs = combined.loc[row, ["cash_sn", "cash_em"]].values[0]
        for cash in obs:
            if pd.notna(cash) and min(abs(cash - partial), abs(cash - total)) > 1e-5:
                raise ValueError(f"分配金额需要重新核实 {code} {date}")
        combined.loc[row, "cash"] = total
        combined.loc[row, "filing"] = url
        combined.loc[row, "verified"] = combined.loc[row, "stock_quality"].eq("一致")
    for (code, date), (cash, stock, _, _, url) in DIFFERENTIAL.items():
        row = combined.code.eq(code) & combined.date.eq(date)
        if row.any():
            if not np.allclose(combined.loc[row, ["cash", "stock"]], [cash, stock]):
                raise ValueError(f"差异化分配与公告不符 {code} {date}")
            combined.loc[row, "filing"] = url
    for (code, date), (bonus, url) in NO_DISTRIBUTION.items():
        row = combined.code.eq(code) & combined.date.eq(date)
        if row.any():
            x = combined.loc[row].iloc[0]
            if x.cash != 0 or not np.isclose(x.stock, bonus) and x.stock != 0:
                raise ValueError(f"重整股本与预期不同 {code} {date}")
            combined.loc[row, "stock"] = 0.0
            combined.loc[row, "verified"] = True
            combined.loc[row, "filing"] = url
    if (combined[["cash", "stock"]] < 0).any(axis=None):
        raise ValueError("分派不可为负")
    return combined.sort_values(keys).reset_index(drop=True)


def event_totals(codes, online=False):
    names = sorted(set(codes) | {e.instrument for e in SWAPS.values()})
    primary = distributions(online)
    primary = primary[primary.SECUCODE.isin(names)]
    return reconcile(sina_distributions(names, online), primary)
