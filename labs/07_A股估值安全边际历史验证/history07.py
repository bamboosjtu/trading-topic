"""按历史有效期重建 A 股横截面。读取公开压缩数据，不执行第三方代码。"""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import tarfile
import zipfile

import numpy as np
import pandas as pd
from archives07 import DATA, archive
from feeds07 import cached

END = "2026-09-24"
A_CODE = r"(?:60\d{4}\.SH|688\d{3}\.SH|(?:00\d{4}|30\d{4})\.SZ)"
HEAD = struct.Struct("<8sII16sQ32s")
TYPES = np.dtype([("field", "<u4"), ("day", "<u4"), ("period", "<u4"), ("value", "<f8"), ("next", "<u8")])
FIELDS = (
    "bps",
    "profit_dedt",
    "roe_waa",
    "roe_dt",
    "ocfps",
    "total_revenue_ps",
    "dtprofit_to_profit",
    "eps",
    "ocf_to_or",
)
PRICE_REF = "https://huggingface.co/datasets/feilongfl/stock_tushare_daily/resolve/25f9f4c0ec9413488f772a21e1720ec73aadc21c/"
PANEL = DATA / "normalized"


def calendar(z):
    days = pd.DatetimeIndex(pd.to_datetime(z.read("cn_data/calendars/day.txt").decode().split()))
    if (
        days[0] != pd.Timestamp("2010-01-04")
        or END not in days
        or not days.is_unique
        or not days.is_monotonic_increasing
        or (days.dayofweek > 4).any()
    ):
        raise ValueError("交易日历异常")
    return days[days <= END]


def core_dates(days):
    """第 5 日确定信号，第 6 日建仓。期末用同月第 6 个交易日。"""
    x = days.to_series().groupby(days.to_period("M"))
    rows = []
    months = set(days.to_period("M"))
    for month in sorted(months):
        if not 2013 <= month.year <= 2023 or month.month not in [5, 9, 11]:
            continue
        if month.year < 2015 and month.month != 9:
            continue
        batch = x.get_group(month)
        if len(batch) < 7:
            raise ValueError("观察月交易日不足")
        for n in (3, 5):
            if month + n * 12 not in months:
                continue
            last = x.get_group(month + n * 12)
            if len(last) < 6 or last.iloc[5] > pd.Timestamp(END):
                continue
            rows.append((month.year, month.month, n, batch.iloc[4], batch.iloc[5], last.iloc[5]))
    return pd.DataFrame(rows, columns=["year", "month", "years", "signal", "entry", "exit"])


def membership(z):
    basic = pd.read_csv(io.BytesIO(z.read("cn_data/stock_basic.csv")), dtype=str)
    basic = basic.rename(columns={"ts_code": "code", "name": "reference_name"})
    basic = basic.loc[
        basic.code.str.fullmatch(A_CODE), ["code", "reference_name", "list_date", "delist_date", "exchange"]
    ].copy()
    basic["list_date"] = pd.to_datetime(basic.list_date)
    basic["delist_date"] = pd.to_datetime(basic.delist_date)
    if basic.duplicated("code").any() or basic.list_date.isna().any():
        raise ValueError("证券列表重复或上市时间缺失")
    names = pd.read_csv(io.BytesIO(z.read("cn_data/industry/names.csv")))
    pieces = []
    for g in names.itertuples():
        raw = z.read("cn_data/industry/" + g.index_code + ".txt")
        rows = pd.read_csv(io.BytesIO(raw), sep="\t", names=["code", "begin", "end"], dtype=str)
        pieces.append(rows.assign(sector=g.industry_name))
    sectors = pd.concat(pieces, ignore_index=True)
    sectors["begin"] = pd.to_datetime(sectors.begin)
    sectors["end"] = pd.to_datetime(sectors.end)
    return basic, sectors


def read_pit(raw):
    """Qlib PIT 版本 2，严格校验字段目录、字节序、记录数和有效负载。"""
    magic, version, size, _, n, digest = HEAD.unpack_from(raw)
    if (
        magic != b"QLPITD2\x00"
        or version != 2
        or size != TYPES.itemsize
        or len(raw) != HEAD.size + n * size
        or hashlib.sha256(raw[HEAD.size :]).digest() != digest
    ):
        raise ValueError("带公告日的财务记录损坏")
    return np.frombuffer(raw, TYPES, offset=HEAD.size)


def financial_panel(z, codes):
    meta = json.loads(z.read("cn_data/financial/fields.json"))["fields"]
    names = {int(i): r["name"] for i, r in meta.items() if r["name"] in FIELDS}
    values = []
    for code in sorted(set(codes)):
        key = f"cn_data/financial/{code}/pit.data"
        try:
            a = read_pit(z.read(key))
        except KeyError:
            continue
        b = a[np.isin(a["field"], list(names)) & (a["period"] >= 201004) & (a["period"] <= 202303)]
        if not len(b):
            continue
        part = pd.DataFrame(b)[["field", "day", "period", "value"]]
        part["field"] = part.field.map(names)
        values.append(part.assign(code=code))
    hist = pd.concat(values, ignore_index=True)
    hist["published"] = pd.to_datetime(hist.day.astype(str), format="%Y%m%d")
    if not hist.period.mod(100).isin([1, 2, 3, 4]).all():
        raise ValueError("无法识别报告季度")
    hist["period"] = pd.to_datetime(
        {"year": hist.period // 100, "month": hist.period % 100 * 3, "day": 1}
    ) + pd.offsets.MonthEnd(0)
    if hist.duplicated(["code", "field", "published", "period"]).any():
        raise ValueError("财报同日有冲突版本")
    return hist.drop(columns="day")


def daily_line(z, code, field, n):
    raw = z.read(f"cn_data/features/{code}/{field}.day.bin")
    points = np.frombuffer(raw, dtype="<f4")
    begin = int(points[0])
    if begin < 0 or begin != points[0] or begin > n:
        raise ValueError("日历偏移异常")
    out = np.full(n, np.nan, np.float32)
    length = min(n - begin, len(points) - 1)
    out[begin : begin + length] = points[1 : length + 1]
    return out


def market_q(z, days, universe):
    """原始日线与总市值，股价绝不使用前复权或后复权数做市值判断。"""
    files = set(z.namelist())
    codes = sorted(c for c in universe if f"cn_data/features/{c}/close.day.bin" in files)
    cols = ["close", "factor", "total_mv", "volume", "up_limit", "down_limit"]
    result = {c: np.empty((len(codes), len(days)), dtype="<f4") for c in cols}
    for i, code in enumerate(codes):
        for field in cols:
            result[field][i] = daily_line(z, code, field, len(days))
    return dict(codes=np.array(codes), days=days.to_numpy(dtype="datetime64[D]"), **result)


def market_b(file, days):
    """原始成交和后复权因子独立于第一套日线。"""
    bars, adjust = {}, {}
    with tarfile.open(file, "r:") as stream:
        for member in stream:
            ident = re.fullmatch(r"raw/(bars_daily|adj_factors)/CN_(SSE|SZSE)_(\d{6})\.parquet", member.name)
            if not ident or not member.isfile():
                continue
            kind, venue, ticker = ident.groups()
            suffix = "SH" if venue == "SSE" else "SZ"
            code = ticker + "." + suffix
            if not re.fullmatch(A_CODE, code):
                continue
            buf = io.BytesIO(stream.extractfile(member).read())
            if kind == "bars_daily":
                cols = ["date", "code", "close", "preclose", "volume", "tradestatus", "isST"]
                f = pd.read_parquet(buf, columns=cols)
                if (
                    f.date.duplicated().any()
                    or code in bars
                    or not f.code.eq(suffix.lower() + "." + ticker).all()
                ):
                    raise ValueError(f"日线身份或唯一键异常 {code}")
                pos = days.get_indexer(pd.to_datetime(f.date))
                if (pos < 0).any():
                    raise ValueError(f"日线与独立日历不符 {code}")
                a = np.full((5, len(days)), np.nan, np.float32)
                for j, col in enumerate(cols[2:]):
                    a[j, pos] = pd.to_numeric(f[col], errors="coerce").to_numpy(np.float32)
                bars[code] = a
            else:
                f = pd.read_parquet(buf)
                if len(f):
                    if not f.code.eq(suffix.lower() + "." + ticker).all():
                        raise ValueError("因子证券错误")
                    dates = pd.to_datetime(f.dividOperateDate)
                    vals = pd.to_numeric(f.backAdjustFactor).to_numpy(float)
                    if (vals <= 0).any() or dates.duplicated().any() or not dates.is_monotonic_increasing:
                        raise ValueError(f"复权因子异常 {code}")
                    adjust[code] = np.r_[1.0, vals][dates.searchsorted(days, "right")].astype(np.float32)
    codes = sorted(bars)
    result = {
        k: np.stack([bars[c][i] for c in codes])
        for i, k in enumerate(["close", "previous", "volume", "active", "st"])
    }
    one = np.ones(len(days), np.float32)
    return dict(
        codes=np.array(codes),
        days=days.to_numpy(dtype="datetime64[D]"),
        factor=np.stack([adjust.get(c, one) for c in codes]),
        **result,
    )


def regulator_panel(online=False):
    with tarfile.open(archive("bars", online), "r:") as archive_file:
        buf = archive_file.extractfile("raw/industry_snapshots/industry_monthly.parquet").read()
    frame = pd.read_parquet(io.BytesIO(buf))
    frame["ticker"] = frame.code.str.slice(3) + "." + frame.code.str.slice(0, 2).str.upper()
    frame["asof"] = pd.to_datetime(frame.snapshot_date)
    frame["released"] = pd.to_datetime(frame.updateDate)
    if frame.duplicated(["ticker", "asof"]).any():
        raise ValueError("证监会行业月表重复")
    frame.to_parquet(PANEL / "regulator.parquet", index=False)
    return frame


def early_cross(date, online=False):
    """同一 Tushare 来源的独立历史快照，用于覆盖核查，不能冒充独立供应商。"""
    k = pd.Timestamp(date).strftime("%Y%m%d")
    raw = cached("early/" + k, PRICE_REF + k + ".parquet", online=online, kind="blob")
    q = pd.read_parquet(io.BytesIO(raw))
    if q.ts_code.duplicated().any() or not q.trade_date.astype(str).eq(k).all():
        raise ValueError(f"历史截面主键不符 {k}")
    return q.set_index("ts_code")


def prepare_quotes(online=False):
    PANEL.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive("financial", online)) as z:
        days = calendar(z)
        basic, sectors = membership(z)
        basic.to_parquet(PANEL / "basic.parquet", index=False)
        sectors.to_parquet(PANEL / "sectors.parquet", index=False)
        core_dates(days).to_parquet(PANEL / "schedule.parquet", index=False)
        quotes = market_q(z, days, basic.loc[basic.list_date <= END, "code"].tolist())
        print("主行情", len(quotes["codes"]), len(days), flush=True)
        np.savez(PANEL / "quotes.npz", **quotes)
        del quotes
    return days


def prepare_backup(days, online=False):
    other = market_b(archive("bars", online), days)
    print("复核行情", len(other["codes"]), flush=True)
    np.savez(PANEL / "check.npz", **other)


def prepare_archives(online=False):
    prepare_backup(prepare_quotes(online), online)
