"""退市板块只作报价敏感性对照。股东继续持有，不假设能按此价格全额变现。"""

from __future__ import annotations

import gzip
import json
import random
import time

import numpy as np
import pandas as pd
from archives07 import RAW
from events07 import UNCERTAIN
from feeds07 import EM_SESSION, em_table
from history07 import END

OTC_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"


def em_get(ticker):
    time.sleep(1.65 + random.random() * 0.55)
    response = EM_SESSION.get(
        OTC_URL,
        params={
            "secid": "0." + ticker,
            "klt": 101,
            "fqt": 0,
            "beg": "20190701",
            "end": "20260924",
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        },
        timeout=(10, 30),
    )
    response.raise_for_status()
    return response.content


def otc_panel(equity, online=False):
    frames = []
    for code, ev in UNCERTAIN.items():
        no = ev.instrument
        records = em_table(
            f"otc_shares/{no}",
            "RPT_F10_EH_EQUITY",
            "SECUCODE,ORG_CODE,END_DATE,NOTICE_DATE,TOTAL_SHARES,CHANGE_REASON",
            f'(SECURITY_CODE="{no}")',
            "END_DATE",
            size=200,
            online=online,
        )
        origin = equity.loc[equity.SECUCODE.eq(code)].sort_values("END_DATE").iloc[-1]
        if not records.ORG_CODE.eq(origin.ORG_CODE).all():
            raise ValueError("原股与退市板块主体不符")
        after = records[(records.END_DATE >= ev.date) & (records.END_DATE.str[:10] <= END)]
        if after.CHANGE_REASON.str.contains("送股|转增|缩股|合并|拆股").any():
            raise ValueError(f"股份换算尚待核实 {code}")
        cache = RAW / f"neeq-{no}.gz"
        if not cache.exists() and online:
            data = em_get(no)
            if json.loads(data).get("data"):
                cache.write_bytes(gzip.compress(data, mtime=0))
        if not cache.exists():
            if no == "400106":
                continue
            raise FileNotFoundError(no)
        q = json.loads(gzip.decompress(cache.read_bytes()))["data"]
        if q["code"] != no:
            raise ValueError("退市报价代码不符")
        for line in q["klines"]:
            values = line.split(",")
            date, close, volume = values[0], float(values[2]), float(values[5])
            if ev.date <= date <= END and close > 0 and volume > 0:
                frames.append((code, no, origin.ORG_CODE, date, close, volume))
    marks = pd.DataFrame(frames, columns=["code", "otc", "issuer", "date", "close", "volume"])
    if marks.duplicated(["code", "date"]).any():
        raise ValueError("同日退市报价不唯一")
    marks["date"] = pd.to_datetime(marks.date)
    return marks.sort_values(["code", "date"]).reset_index(drop=True)


def quote_stress(path, entry, exit_, days, code, otc, lag=31):
    """原股数按一比一确权。一个月内无转让记录时不能把旧成交冒充当前报价。"""
    if code not in UNCERTAIN or not path.unclear[exit_]:
        return np.nan, pd.NaT
    sub = otc.loc[(otc.code == code) & (otc.date <= days[exit_])]
    if sub.empty:
        return np.nan, pd.NaT
    last = sub.iloc[-1]
    if (days[exit_] - last.date).days > lag:
        return np.nan, last.date
    last_price = path.close[exit_]
    return path.last_value[exit_] / path.total[entry] * last.close / last_price, last.date
