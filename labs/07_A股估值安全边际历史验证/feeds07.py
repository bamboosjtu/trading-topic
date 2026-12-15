"""独立保留历史时点资料，分批串行、有摘要、可断点复核。"""

from __future__ import annotations

import gzip
import hashlib
import json
import random
import time

import pandas as pd
import requests
from archives07 import RAW

EM = "https://datacenter-web.eastmoney.com/api/data/v1/get"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"
S = requests.Session()
S.headers.update({"User-Agent": UA})
EM_SESSION = requests.Session()
EM_SESSION.headers.update({"User-Agent": UA, "Referer": "https://data.eastmoney.com/"})


def em_get(params):
    time.sleep(1.60 + random.random() * 0.55)
    return EM_SESSION.get(EM, params=params, timeout=(12, 55))


def cached(key, url, params=None, *, online=False, kind="json"):
    dest = RAW / (key + ".gz")
    if dest.is_file():
        obj = gzip.decompress(dest.read_bytes())
        return json.loads(obj) if kind == "json" else obj
    if not online:
        raise FileNotFoundError(key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(4):
        try:
            if url == EM:
                response = em_get(params)
            else:
                time.sleep(0.55)
                response = S.get(url, params=params, timeout=(10, 35))
            if response.status_code in [403, 429]:
                raise RuntimeError(f"服务端拒绝请求，停止 {key}")
            response.raise_for_status()
            buf = response.content
            if not buf:
                raise ValueError("空响应")
            result = json.loads(buf) if kind == "json" else buf
            if url == EM and not result.get("result"):
                raise RuntimeError(f"无法取表 {key} {str(result.get('message'))[:65]}")
            if kind == "html" and b"<html" not in buf.lower():
                raise ValueError("网页异常")
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(gzip.compress(buf, compresslevel=3, mtime=0))
            tmp.replace(dest)
            return result
        except (requests.RequestException, ValueError):
            if attempt == 3:
                raise RuntimeError(f"无法取得 {key}") from None
            time.sleep(4 + 5 * attempt)


def em_table(key, report, fields, where, order, *, online=False, size=5000):
    rows = []
    params = {
        "reportName": report,
        "columns": fields,
        "filter": where,
        "sortColumns": order,
        "sortTypes": ",".join(["1"] * len(order.split(","))),
        "pageSize": size,
        "source": "WEB",
        "client": "WEB",
    }
    mark = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]
    i, pages, count = 1, 1, None
    while i <= pages:
        page = cached(f"em/{key}-{mark}-{i:03}", EM, dict(params, pageNumber=i), online=online)["result"]
        if count is not None and count != int(page["count"]):
            raise ValueError("两次请求间总样本数改变")
        pages, count = int(page["pages"]), int(page["count"])
        rows.extend(page["data"])
        i += 1
    if len(rows) != count or not len(rows):
        raise ValueError(f"{key} 分页不完整")
    return pd.DataFrame(rows)


def share_history(online=False):
    tables = []
    for year, end in [(1990, 2002), (2003, 2007), (2008, 2009)] + [(y, y) for y in range(2010, 2025)]:
        key = f"equity/{year}"
        part = em_table(
            key,
            "RPT_F10_EH_EQUITY",
            "SECUCODE,SECURITY_CODE,ORG_CODE,SECURITY_TYPE_CODE,END_DATE,TOTAL_SHARES,NOTICE_DATE,LISTING_DATE,CHANGE_REASON",
            f"(END_DATE>='{year}-01-01')(END_DATE<='{end}-12-31')",
            "END_DATE,SECUCODE,NOTICE_DATE",
            online=online,
        )
        if online:
            print(year, len(part), part.SECUCODE.str.endswith((".SH", ".SZ", ".BJ")).sum(), flush=True)
        tables.append(part)
    return pd.concat(tables, ignore_index=True)


def market_reference(date, online=False):
    return em_table(
        f"reference/{date}",
        "RPT_VALUEANALYSIS_DET",
        "SECUCODE,ORG_CODE,TRADE_DATE,CLOSE_PRICE,TOTAL_SHARES,TOTAL_MARKET_CAP,BOARD_NAME,PB_MRQ,PE_TTM",
        f"(TRADE_DATE='{date}')",
        "SECUCODE",
        online=online,
    )


def sina_report(code, kind="gjzb", online=False):
    """只读取公开定期报表摘要。股票代码采用标准 XXXXXX.SH / SZ。"""
    ticker, place = code.split(".")
    if place not in ("SZ", "SH") or not ticker.isdigit() or len(ticker) != 6:
        raise ValueError("非沪深股票")
    symbol = place.lower() + ticker
    url = "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
    size = 72 if kind == "gjzb" else 68
    obj = cached(
        f"sina/{kind}/{symbol}",
        url,
        {"paperCode": symbol, "source": kind, "type": 0, "page": 1, "num": size},
        online=online,
    )
    data = obj["result"].get("data")
    if not data or not isinstance(data, dict):
        return {}
    return data.get("report_list", {}) or {}


def collect_sina(codes, kind):
    missing = []
    for i, c in enumerate(sorted(set(codes))):
        try:
            if not sina_report(c, kind, True):
                missing.append(c)
        except RuntimeError as err:
            if "拒绝" in str(err):
                raise
            missing.append(c)
        if i % 30 == 0:
            print(kind, i + 1, c, len(missing), flush=True)
    print("未取得", kind, missing, flush=True)


def filing(code, kind, online=False):
    """每个代码一张全历史表，保留首次公告与供应商最近修订日。"""
    base = "SECUCODE,ORG_TYPE,REPORT_DATE,NOTICE_DATE,UPDATE_DATE,CURRENCY,"
    if kind == "main":
        report = "MAINFINADATA"
        cols = "ROEJQ,BPS,TOTALOPERATEREVE,PARENTNETPROFIT,KCFJCXSYJLR,MGJYXJJE"
    elif kind == "cash":
        report = "GCASHFLOW"
        cols = "NETCASH_OPERATE,CONSTRUCT_LONG_ASSET"
    elif kind in ("G", "I", "S", "B"):
        report = kind + "BALANCE"
        cols = "TOTAL_PARENT_EQUITY,OTHER_EQUITY_TOOL,SHARE_CAPITAL"
        if kind == "G":
            cols += ",MONETARYFUNDS,ACCOUNTS_RECE,INVENTORY,CONTRACT_LIAB,SHORT_LOAN,LONG_LOAN"
        if kind == "B":
            cols += ",LOAN_ADVANCE"
    else:
        raise ValueError(kind)
    start = "2011-06-30" if kind == "main" else "2009-01-01"
    dates = f"(REPORT_DATE>='{start}')(REPORT_DATE<='2023-09-30')"
    f = em_table(
        f"filing/{kind}/{code}",
        "RPT_F10_FINANCE_" + report,
        base + cols,
        f'(SECUCODE="{code}")' + dates,
        "REPORT_DATE",
        size=50 if kind == "main" else 80,
        online=online,
    )
    if not f.SECUCODE.eq(code).all() or f.REPORT_DATE.duplicated().any():
        raise ValueError(f"{code} 财务记录身份或期间重复")
    return f


def collect_filings(codes, online=False, steps=("main", "balance", "cash")):
    reports, problems = {}, []
    for step in steps:
        for i, code in enumerate(sorted(set(codes))):
            if online and i % 60 == 0:
                print(step, i + 1, code, len(problems), flush=True)
            if step == "main":
                kinds = ["main"]
            else:
                try:
                    kinds = sorted(
                        {
                            {"通用": "G", "银行": "B", "保险": "I", "证券": "S"}[s]
                            for s in reports.get((code, "main"), pd.DataFrame()).get("ORG_TYPE", [])
                        }
                    )
                    if not kinds:
                        kinds = sorted(
                            {
                                {"通用": "G", "银行": "B", "保险": "I", "证券": "S"}[s]
                                for s in filing(code, "main").ORG_TYPE
                            }
                        )
                except (FileNotFoundError, KeyError):
                    problems.append((code, step, "无报表类型"))
                    continue
                if step == "cash":
                    kinds = ["cash"] if "G" in kinds else []
            for k in kinds:
                try:
                    reports[code, k] = filing(code, k, online)
                except (RuntimeError, FileNotFoundError, ValueError) as e:
                    if "拒绝" in str(e):
                        raise
                    problems.append((code, k, str(e)[:70]))
        if online:
            print("完成", step, len(problems), problems[-4:], flush=True)
    return reports, problems


def rates(online=False):
    return em_table(
        "rates/10y",
        "RPTA_WEB_TREASURYYIELD",
        "SOLAR_DATE,EMM00166466",
        "(SOLAR_DATE>='2012-01-01')(SOLAR_DATE<='2023-12-31')",
        "SOLAR_DATE",
        online=online,
    )


def cash_page(code, online=False):
    ticker = code.split(".")[0]
    url = f"https://money.finance.sina.com.cn/corp/go.php/vISSUE_ShareBonus/stockid/{ticker}.phtml"
    return cached(f"dividend/{code}", url, kind="html", online=online)


def distributions(online=False):
    parts = []
    for y in range(2013, 2027):
        stop = "2026-09-24" if y == 2026 else f"{y}-12-31"
        start = "2013-09-01" if y == 2013 else f"{y}-01-01"
        obj = em_table(
            f"distributions/{y}",
            "RPT_SHAREBONUS_DET",
            "SECUCODE,REPORT_DATE,EX_DIVIDEND_DATE,BONUS_IT_RATIO,PRETAX_BONUS_RMB,ASSIGN_PROGRESS,NOTICE_DATE,IMPL_PLAN_PROFILE",
            f"(EX_DIVIDEND_DATE>='{start}')(EX_DIVIDEND_DATE<='{stop}')",
            "EX_DIVIDEND_DATE,SECUCODE,REPORT_DATE",
            online=online,
            size=500,
        )
        parts.append(obj)
        if online:
            print(y, len(obj), flush=True)
    return pd.concat(parts, ignore_index=True)
