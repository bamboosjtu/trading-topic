"""发布与重放的输入。决策快照只包含派生指标和财务时钟，不含结果。"""

from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
from bank08 import certified, publish_bank
from base08 import HASHES, HOME, sha, universe, unpack
from risk08 import DIM, KEY, ensure_visible, risk_flags

PUBLIC = HOME / "evidence"
DATECOLS = [
    "signal",
    "report",
    "last_disclosure",
    "rate_date",
    "finance_asof",
    "bank_end",
    "impairment_end",
    "interest_end",
    "macro_asof",
    "released",
    "released_prior",
    "asof",
]
FIXED_FILES = [
    "bank_review.tsv",
    "bank_supplemental_checks.tsv",
    "supplements.tsv",
    "0-研究设计.md",
    "1b-地产漏判诊断.md",
]


def encode(frame):
    if (
        len(frame.select_dtypes("number").columns)
        and np.isinf(frame.select_dtypes("number").to_numpy(float)).any()
    ):
        raise ValueError("派生数据存在无穷值")
    tmp = frame.copy()
    for c in tmp:
        if c in DATECOLS:
            tmp[c] = pd.to_datetime(tmp[c]).dt.strftime("%Y-%m-%d")
    return gzip.compress(
        tmp.to_json(orient="split", index=False, force_ascii=False, double_precision=14).encode("utf8"),
        compresslevel=8,
        mtime=0,
    )


def decode(buf):
    f = unpack(buf)
    for c in DATECOLS:
        if c in f:
            f[c] = pd.to_datetime(f[c], format="%Y-%m-%d")
    return f


def read_inputs(path=PUBLIC):
    proof = json.loads((path / "manifest.json").read_text(encoding="utf8"))
    if proof["previous"] != HASHES:
        raise ValueError("前一实验版本与发布不一致")
    for name, digest in proof["material"].items():
        file = (HOME if name in FIXED_FILES else path) / name
        body = file.read_bytes() if name.endswith(".gz") else file.read_text(encoding="utf8").encode()
        if sha(body) != digest:
            raise ValueError(f"数据或研究说明变更 {name}")
    primary = decode((path / "metrics.json.gz").read_bytes())
    alt = decode((path / "relaxed.json.gz").read_bytes())
    if primary.duplicated(KEY).any() or alt.duplicated(KEY).any():
        raise ValueError("决策横截面不唯一")
    # 单源诊断仅替换实际发生变化的字段，绝不替换估值和股票池。
    if set(alt) - set(primary) or {"margin", "pb", "sector", "model", "recent", "normal"}.intersection(
        alt.columns
    ):
        raise ValueError("诊断输入改变了研究对象")
    if not primary[KEY].equals(alt[KEY]):
        raise ValueError("单源诊断与原样本错位")
    relaxed = primary.copy()
    for col in alt:
        if col not in KEY:
            relaxed[col] = alt[col].combine_first(primary[col])
    return primary, relaxed, proof


def when_scored(primary, secondary):
    mark = risk_flags(primary)
    loose = risk_flags(secondary)
    if not mark[KEY].equals(loose[KEY]):
        raise ValueError("单源诊断错位")
    mark["expanded_score"] = loose.score
    return mark


def baseline_check(frame):
    base = universe().sort_values(KEY).reset_index(drop=True)
    if not base[KEY].equals(frame[KEY]) or not frame.sector.eq(base.sector).all():
        raise ValueError("与上轮决策日历不一致")
    for k in ("normal", "recent", "pb"):
        np.testing.assert_allclose(frame[k], base[k], rtol=0, atol=1e-10)
    if not (frame["report"] == base.report).all():
        raise ValueError("财报期末变动")
    if len(frame) != 4085 or len(base[base.signal.dt.month == 9]) != 1385:
        raise ValueError("主样本数变动")


def prepare(path):
    """上游行情、财务和行业数据全部在本地后做完整复算。"""
    from accounts08 import clean_portal, prepare_accounts
    from cycles08 import observations, signals
    from derive08 import design, price_signals

    print("重建当时可见财务记录", flush=True)
    one, two, audit = prepare_accounts(clean_portal())
    p = price_signals()
    industry = signals(observations(), p.signal.unique())
    bank = certified()
    raw = design(p, one, industry, bank)
    sensitivity = design(p, two, industry, bank)
    return freeze(path, raw, sensitivity, bank, audit)


def freeze(path, raw, sensitivity, bank, audit):
    from property08 import property_source

    path.mkdir(parents=True, exist_ok=True)
    ensure_visible(raw)
    baseline_check(raw)
    cols = [c for c in raw if c in KEY or not raw[c].equals(sensitivity[c])]
    patch = sensitivity[cols].copy()
    for col in cols:
        if col in KEY:
            continue
        if (raw[col].notna() & sensitivity[col].isna()).any():
            raise ValueError(f"单源诊断关闭已核实字段 {col}")
        patch[col] = patch[col].where(sensitivity[col].ne(raw[col]))
    files = {
        "metrics.json.gz": encode(raw),
        "relaxed.json.gz": encode(patch),
        "property.tsv": property_source().to_csv(index=False, sep="\t", lineterminator="\n").encode("utf8"),
        "banks.tsv": publish_bank(bank).encode("utf8"),
        "audit.tsv": audit.to_csv(index=False, sep="\t", lineterminator="\n").encode("utf8"),
    }
    for name, buf in files.items():
        (path / name).write_bytes(buf)
    primary = when_scored(raw, sensitivity)
    evidence = {k: sha(v) for k, v in files.items()}
    evidence.update({name: sha((HOME / name).read_text(encoding="utf8").encode()) for name in FIXED_FILES})
    proof = {
        "study_date": "2026-12-15",
        "close": "2026-09-24",
        "origin": "a6b72ecf7bc1d319b828a6edb1aa80a418917186",
        "previous": HASHES,
        "material": evidence,
        "decisions": len(raw),
        "dates": raw.signal.nunique(),
        "codes": raw.code.nunique(),
        "bank_periods": len(bank),
        "bank_verified": int(bank[[k + "_accepted" for k in ["npl", "cover", "capital"]]].sum().sum()),
        "strict_above_yuan": 50000000000,
        "primary_month": 9,
        "cuts": [20, 30],
        "risk_count": 2,
    }
    (path / "manifest.json").write_text(
        json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n"
    )
    a, b, _ = read_inputs(path)
    pd.testing.assert_frame_equal(sensitivity, b, check_dtype=False, atol=1e-10, rtol=0)
    re = when_scored(a, b)
    baseline_check(a)
    keys = [*DIM, "score", "covered", "why", "expanded_score"]
    pd.testing.assert_frame_equal(re[keys], primary[keys], check_dtype=False)
    for col in ("margin", "高折现率", "低折现率"):
        for lim in [0.2, 0.3]:
            np.testing.assert_array_equal(raw[col].ge(lim), a[col].ge(lim))
    print("复核完毕，决策端未读取未来持仓", proof["decisions"], "个时点")
    return proof
