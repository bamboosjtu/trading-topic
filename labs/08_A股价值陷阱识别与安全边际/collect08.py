"""研究日的补充采集。联网只在命令行显式指定，未授权时不触碰网络。"""

from __future__ import annotations

import gzip
import json
import random
import re
import time
from urllib.parse import urlencode

import pandas as pd
import requests
from base08 import LOCAL, RAW, SEVEN, bank_requests, sha, universe

CN = "https://www.cninfo.com.cn/new/"
EM = "https://datacenter-web.eastmoney.com/api/data/v1/get"
SINA = "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36"
HTTP = requests.Session()
HTTP.headers.update({"User-Agent": UA})
EAST = requests.Session()
EAST.headers.update({"User-Agent": UA, "Referer": "https://data.eastmoney.com/"})


def em_get(params):
    time.sleep(1.6 + random.random() * 0.5)
    return EAST.get(EM, params=params, timeout=(12, 55))


def request(key, url, *, online=False, params=None, post=None, kind="json"):
    path = RAW / (key + (".pdf" if kind == "pdf" else ".gz"))
    if path.exists():
        if kind == "pdf":
            return path
        return json.loads(gzip.decompress(path.read_bytes()))
    if not online:
        raise FileNotFoundError(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            if url == EM:
                r = em_get(params)
            else:
                time.sleep(0.85 + random.random() * 0.4)
                if post is not None:
                    r = HTTP.post(
                        url,
                        data=post,
                        headers={
                            "X-Requested-With": "XMLHttpRequest",
                            "Referer": CN + "commonUrl/pageOfSearch?url=disclosure/list/search",
                        },
                        timeout=(12, 48),
                    )
                else:
                    r = HTTP.get(url, params=params, timeout=(12, 75))
            if r.status_code in (403, 429):
                raise RuntimeError(f"站点拒绝访问，停止该源 {key}")
            if r.status_code == 404:
                raise FileNotFoundError(key)
            r.raise_for_status()
            if kind == "pdf":
                if not (r.content.startswith(b"%PDF") and b"%%EOF" in r.content[-8192:]):
                    raise ValueError("报告不完整")
                buf = r.content
            else:
                obj = json.loads(r.content)
                if url == EM and not obj.get("result"):
                    raise ValueError("财报查询无数据")
                if post and not obj.get("announcements"):
                    raise ValueError("没有返回公告")
                buf = gzip.compress(r.content, compresslevel=5, mtime=0)
            part = path.with_suffix(".part")
            part.write_bytes(buf)
            part.replace(path)
            return path if kind == "pdf" else obj
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise OSError(f"获取或解析失败 {key}") from None
            time.sleep(4 + 5 * attempt)


def report_index(code, org, online=False):
    bare = code[:6]
    col = "sse" if code.endswith(".SH") else "szse"
    p = {
        "stock": bare + "," + org,
        "tabName": "fulltext",
        "pageNum": 1,
        "pageSize": 30,
        "column": col,
        "plate": "",
        "category": "category_bndbg_szsh;category_ndbg_szsh",
        "searchkey": "",
        "seDate": "2014-01-01~2023-10-31",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    index = {}
    for i in range(1, 7):
        j = request(f"cn/{code}-{i}", CN + "hisAnnouncement/query", post=dict(p, pageNum=i), online=online)
        for r in j["announcements"]:
            name = re.sub(r"\s+|<.*?>", "", r["announcementTitle"])
            if any(
                x in name
                for x in [
                    "摘要",
                    "英文",
                    "说明",
                    "更正",
                    "修订",
                    "补充",
                    "更新",
                    "取消",
                    "英文版",
                    "英文稿",
                ]
            ):
                continue
            path = r["adjunctUrl"]
            match = re.fullmatch(r"finalpage/(20\d{2}-\d\d-\d\d)/\d+\.[pP][dD][fF]", path)
            if not match or r["secCode"] != bare or "H股" in name:
                continue
            date = pd.Timestamp(match[1])
            year = re.search(r"20[12]\d", name)
            half = "半年度" in name or "中期报告" in name or "半年报" in name
            y = int(year[0]) if year else date.year - int(not half)
            if not half and "年度报告" not in name and "年报" not in name:
                continue
            end = pd.Timestamp(y, 6, 30) if half else pd.Timestamp(y, 12, 31)
            if not 0 < (date - end).days < 185:
                continue
            row = {
                "code": code,
                "period": str(end.date()),
                "released": match[1],
                "title": name,
                "source": "https://static.cninfo.com.cn/" + path,
            }
            if end not in index or index[end]["released"] > row["released"]:
                index[end] = row
        if i * 30 >= int(j["totalAnnouncement"]):
            break
    return index


def cn_catalog(online=False):
    stocks = request("cn/mapping", CN + "data/szse_stock.json", online=online)
    ids = {s["code"]: s["orgId"] for s in stocks["stockList"] if s.get("orgId")}
    lines = []
    for code, dates in sorted(bank_requests().items()):
        docs = report_index(code, ids[code[:6]], online)
        missing = sorted(str(x.date()) for x in dates if x not in docs)
        print(code, len(dates), "missing", missing, flush=True)
        lines.extend(docs[t] for t in sorted(dates) if t in docs)
    df = pd.DataFrame(lines)
    if df.duplicated(["code", "period"]).any():
        raise ValueError("公告重复")
    df.to_csv(LOCAL / "catalog.csv", index=False, encoding="utf8")
    return df


def pdf_path(r):
    return "bank/" + r.code + "-" + r.period + "-" + r.source.split("/")[-1].split(".")[0]


def fetch_reports(online=False):
    listing = cn_catalog(online)
    failures = []
    for i, r in enumerate(listing.itertuples()):
        try:
            request(pdf_path(r), r.source, kind="pdf", online=online)
        except OSError:
            failures.append((r.code, r.period))
        if i % 20 == 0:
            print("PDF", i + 1, len(listing), "missing", len(failures), flush=True)
    supplement = pd.read_csv(LOCAL.parent / "supplements.tsv", sep="\t")
    for row in supplement.drop_duplicates("file").itertuples():
        try:
            request("supplement/" + row.file, row.url, kind="pdf", online=online)
        except OSError:
            failures.append((row.code, row.period))
    print("未下载", failures)
    return failures


def sources():
    all_codes = set(universe().code)
    return {
        kind: sorted(
            {f.name.split("-")[0] for f in (SEVEN / "data" / "raw" / "em" / "filing" / kind).glob("*.gz")}
            & all_codes
        )
        for kind in ["G", "S", "I", "B"]
    }


def sina_income(code, online=False):
    symbol = code[-2:].lower() + code[:6]
    j = request(
        "sina_income/" + code,
        SINA,
        online=online,
        params={"paperCode": symbol, "source": "lrb", "type": 0, "page": 1, "num": 64},
    )
    records = j["result"].get("data")
    if not isinstance(records, dict):
        return {}
    return records.get("report_list") or {}


def pull_sina(online=False):
    problems = []
    pool = sources()
    ordered = sorted(set(pool["G"] + pool["I"] + pool["S"]))
    if not ordered:
        raise ValueError("请先准备 Lab 07 的历史档案")
    for i, code in enumerate(ordered):
        try:
            if not sina_income(code, online):
                problems.append(code)
        except OSError:
            problems.append(code)
        if i % 25 == 0:
            print("新浪利润表", i + 1, len(ordered), len(problems), flush=True)
    print("未取", problems)
    return problems


META = "SECUCODE,ORG_TYPE,REPORT_DATE,NOTICE_DATE,UPDATE_DATE,CURRENCY,"
EXTRA = {
    "GBALANCE": "TOTAL_ASSETS,TOTAL_LIABILITIES,TOTAL_CURRENT_LIAB,NONCURRENT_LIAB_1YEAR,BOND_PAYABLE,TOTAL_OTHER_RECE,GOODWILL,ADVANCE_RECEIVABLES,CONTRACT_ASSET,SHORT_LOAN,LONG_LOAN,MONETARYFUNDS",
    "BBALANCE": "ACCEPT_DEPOSIT,TOTAL_ASSETS,TOTAL_LIABILITIES,BOND_PAYABLE,LOAN_ADVANCE",
    "IBALANCE": "TOTAL_ASSETS,TOTAL_LIABILITIES,GOODWILL,BOND_PAYABLE",
    "SBALANCE": "TOTAL_ASSETS,TOTAL_LIABILITIES,GOODWILL,BOND_PAYABLE",
    "MAINFINADATA": "TOTALDEPOSITS,GROSSLOANS,NEWCAPITALADER,NONPERLOAN,BLDKBBL,FIRST_ADEQUACY_RATIO,NET_INTEREST_MARGIN,LOAN_ADVANCES,NON_PERFORMING_LOAN,OVERDUE_LOANS,LOAN_PROVISION_RATIO",
    "GINCOME": "OPERATE_PROFIT,OPERATE_COST,FE_INTEREST_EXPENSE,ASSET_IMPAIRMENT_INCOME,CREDIT_IMPAIRMENT_INCOME,ASSET_IMPAIRMENT_LOSS,CREDIT_IMPAIRMENT_LOSS",
    "IINCOME": "OPERATE_PROFIT,ASSET_IMPAIRMENT_LOSS,CREDIT_IMPAIRMENT_LOSS",
    "SINCOME": "OPERATE_PROFIT,ASSET_IMPAIRMENT_LOSS,CREDIT_IMPAIRMENT_LOSS",
}


def em_batch(report, codes, online=False):
    single = report == "MAINFINADATA"
    where = (
        '(SECUCODE="' + codes[0] + '")'
        if single
        else "(SECUCODE in (" + ",".join('"' + c + '"' for c in codes) + "))"
    )
    where += "(REPORT_DATE>='2012-01-01')(REPORT_DATE<='2023-09-30')"
    params = {
        "reportName": "RPT_F10_FINANCE_" + report,
        "columns": META + EXTRA[report],
        "filter": where,
        "sortColumns": "REPORT_DATE" if single else "SECUCODE,REPORT_DATE",
        "sortTypes": "1" if single else "1,1",
        "pageSize": 50 if single else 500,
        "source": "WEB",
        "client": "WEB",
    }
    tag = sha(urlencode(params).encode())[:14]
    rows = []
    count = None
    for i in range(1, 12):
        q = request(f"em/{report}/{tag}-{i}", EM, online=online, params=dict(params, pageNumber=i))
        p = q["result"]
        if count is not None and p["count"] != count:
            raise ValueError("资料总数在请求间改变")
        count = p["count"]
        rows.extend(p["data"])
        if i >= p["pages"]:
            break
    if len(rows) != count:
        raise ValueError(f"分页不完整 {report} {tag}")
    out = pd.DataFrame(rows)
    if not set(out.SECUCODE) <= set(codes) or out.duplicated(["SECUCODE", "REPORT_DATE"]).any():
        raise ValueError("分页股票或期间错误")
    if not set(params["columns"].split(",")) <= set(out):
        raise ValueError("公开表字段缺失 " + report)
    return out


def pull_em(online=False):
    pool = sources()
    if not pool["G"]:
        raise ValueError("需要 Lab 07 历史报表")
    folder = LOCAL / "extra"
    folder.mkdir(exist_ok=True)
    for report in [
        "MAINFINADATA",
        "BBALANCE",
        "IBALANCE",
        "SBALANCE",
        "GBALANCE",
        "IINCOME",
        "SINCOME",
        "GINCOME",
    ]:
        codes = pool["B" if report == "MAINFINADATA" else report[0]]
        count = 1 if report == "MAINFINADATA" else 30
        tables = []
        for i in range(0, len(codes), count):
            batch = codes[i : i + count]
            tables.append(em_batch(report, batch, online))
            if (i // count) % 7 == 0:
                print(report, i + len(batch), len(codes), flush=True)
        df = pd.concat(tables, ignore_index=True)
        if not set(df.SECUCODE) == set(codes):
            raise ValueError(f"缺少补充财务表 {report} {set(codes) - set(df.SECUCODE)}")
        df.to_parquet(folder / (report + ".parquet"), index=False)
        print("补充表", report, len(df), flush=True)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("source", choices=["cn", "em", "sina"])
    p.add_argument("--online", action="store_true", help="允许获取缺失的补充资料")
    a = p.parse_args()
    missing = {"em": pull_em, "sina": pull_sina, "cn": fetch_reports}[a.source](a.online)
    if missing:
        raise SystemExit(1)
