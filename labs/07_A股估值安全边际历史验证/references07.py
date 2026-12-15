"""市场全收益基准与折现率核验。只按实际股票开市日取值。"""

from __future__ import annotations

import gzip
import json
import subprocess
import time
from urllib.parse import urlencode

import numpy as np
import pandas as pd
from archives07 import RAW
from feeds07 import rates
from history07 import END
from signals07 import contextual_rates

BONDS = "https://yield.chinabond.com.cn/cbweb-czb-web/czb/"
CSI = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
BENCHMARKS = {"H00300": "沪深300全收益指数", "H00985": "中证全指全收益指数", "000300": "沪深300指数"}


def official(key, url, online, referer="https://www.csindex.com.cn/"):
    name = RAW / (key + ".gz")
    if name.exists():
        return json.loads(gzip.decompress(name.read_bytes()))
    if not online:
        raise FileNotFoundError(f"缺少原表 {key}")
    name.parent.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        try:
            time.sleep(0.70)
            reply = subprocess.run(
                [
                    "curl",
                    "-q",
                    "--fail",
                    "--silent",
                    "--max-time",
                    "50",
                    "-L",
                    "-e",
                    referer,
                    "-A",
                    "Mozilla/5.0",
                    url,
                ],
                capture_output=True,
                check=True,
                timeout=60,
            )
            records = json.loads(reply.stdout)
            if not records:
                raise ValueError("原表为空")
            name.write_bytes(gzip.compress(reply.stdout, mtime=0))
            return records
        except (ValueError, subprocess.SubprocessError):
            if i == 2:
                raise RuntimeError(f"原表请求失败 {key}") from None
            time.sleep(2 + i * 4)


def indices(days, online=False):
    out = {}
    for code, title in BENCHMARKS.items():
        url = (
            CSI
            + "?"
            + urlencode({"indexCode": code, "startDate": "20130101", "endDate": END.replace("-", "")})
        )
        x = pd.DataFrame(official(code, url, online)["data"])
        if not (x.indexCode.eq(code) & x.indexNameCnAll.eq(title)).all() or x.tradeDate.duplicated().any():
            raise ValueError("指数代码、名称或唯一键有变化")
        x.index = pd.to_datetime(x.tradeDate, format="%Y%m%d")
        out[code] = x.close.reindex(days[days >= "2013-09-01"]).astype(float)
    df = pd.DataFrame(out)
    if (df <= 0).any(axis=None) or not np.isfinite(df.values).all():
        raise ValueError("指数存在非正值或未对齐交易日")
    return df


def curve_checks(dates, online=False):
    bonds = rates(online)
    rows = []
    for signal in sorted(set(dates)):
        day, rate = contextual_rates(bonds, signal)
        stamp = day.strftime("%Y-%m-%d")
        url = BONDS + "czbQueryXy?" + urlencode({"zblx": "xy", "workTime": stamp, "qxmc": "1"})
        data = official("yields/" + stamp, url, online, BONDS + "showHistory?locale=cn_ZH&nameType=1")
        record = next(
            (r for r in data if r["worktime"] == stamp and r["ycDefName"] == "中债国债收益率曲线"), None
        )
        if record is None:
            raise ValueError(f"没有十年国债曲线 {stamp}")
        alt = next(float(x[1]) for x in record["seriesData"] if float(x[0]) == 10) / 100
        rows.append(
            {
                "signal": signal,
                "day": day,
                "rate": rate,
                "official": alt,
                "diff_bp": 1e4 * (rate - alt),
                "url": url,
            }
        )
    return pd.DataFrame(rows)
