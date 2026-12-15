"""只读 Lab 07 的已发布证据。Lab 08 写入独立的本机缓存。"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pandas as pd

HOME = Path(__file__).resolve().parent
LOCAL = HOME / "data"
RAW = LOCAL / "raw"
SEVEN = HOME.parent / "07_A股估值安全边际历史验证"
HASHES = {
    "features": "80167afea6ecc1f10b1218ec55823a482b4dbcc9cca7202054fde42904fa9952",
    "horizons": "8d76a8c27ef7a5c076c471cd36cc14c2d2ddc81810be04a7c364501dd02acc80",
    "economic": "146970af60df3a5d59b4ffb437ee65a2feb7084b1dbba0fe36e78f4c0a062a1f",
}
END = pd.Timestamp("2026-09-24")
FIRST = 2015


def sha(buf):
    return hashlib.sha256(buf).hexdigest()


def unpack(buf):
    obj = json.loads(gzip.decompress(buf))
    return pd.DataFrame(obj["data"], columns=obj["columns"])


def previous(key):
    buf = (SEVEN / "evidence" / (key + ".json.gz")).read_bytes()
    if sha(buf) != HASHES[key]:
        raise ValueError("Lab 07 的输入摘要已改变 " + key)
    f = unpack(buf)
    for c in [
        "signal",
        "entry",
        "exit",
        "report",
        "rate_date",
        "last_disclosure",
        "macro_date",
        "published",
        "date",
        "recovery",
    ]:
        if c in f:
            f[c] = pd.to_datetime(f[c])
    return f


def universe():
    f = previous("features")
    return f[(f.status == "常态") & f.signal.dt.year.ge(FIRST)].copy().reset_index(drop=True)


def bank_period(signal):
    if signal.month == 5:
        return pd.Timestamp(signal.year - 1, 12, 31)
    return pd.Timestamp(signal.year, 6, 30)


def bank_requests():
    u = universe()
    result = {}
    for r in u[u.model.eq("银行")].itertuples():
        p = bank_period(r.signal)
        result.setdefault(r.code, set()).update([p, p - pd.DateOffset(years=1)])
    return result
