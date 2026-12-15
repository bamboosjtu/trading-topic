"""Lab 07 入口。默认离线重算派生参数和全部检验，完整构建必须显式指定。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from archives07 import DATA, HOME, RAW, SOURCES, digest
from evidence07 import appendix
from experiment07 import run_study
from explore07 import interactive
from history07 import END, PANEL
from history_charts import render
from portable07 import PROOF, identical, projection, replay

BASE = DATA / "analysis"
LOCK = HOME / "snapshot.json"


def hashes(payload):
    return {k: hashlib.sha256(buf).hexdigest() for k, buf in payload.items()}


def record(tables, payload):
    archives = {}
    for tag, (url, size, expected) in SOURCES.items():
        f = RAW / url.split("/")[-1]
        if f.stat().st_size != size or digest(f) != expected:
            raise ValueError("归档校验不符 " + tag)
        archives[tag] = {"url": url, "size": size, "sha256": expected}
    public = tables["market_counts"].query("signal.dt.year>=2015", engine="python")
    dirs = {}
    for folder in ["em", "sina", "macro", "dividend", "yields", "early"]:
        raw = [p for p in (RAW / folder).rglob("*.gz")]
        dirs[folder] = len(raw)
    normalized = {}
    for key in ["basic", "sectors", "schedule", "portal", "financial"]:
        f = pd.read_parquet(PANEL / (key + ".parquet"))
        normalized[key] = {"rows": len(f), "companies": int(f.code.nunique()) if "code" in f else None}
    selected = tables["screened"]
    traded = selected[selected.entered]
    macro = tables["macro"]
    obs = tables["outcomes"]
    known = obs[obs.matched_days >= 0.98]
    div = tables["dividends"]
    return {
        "study_date": "2026-12-15",
        "market_end": END,
        "currency": "CNY",
        "strict_threshold_yuan": 50000000000,
        "plan": "每年5、9、11月第5个开市日信号，第6个交易日建仓。9月主样本从2015年开始。",
        "source_files": archives,
        "normalized": normalized,
        "local_batches": dirs,
        "signal_count": len(public),
        "all_codes": int(traded.code.nunique()),
        "delayed_cap": int((traded.conflict).sum()),
        "decisions": len(traded),
        "priced": int(tables["signals"].margin.notna().sum()),
        "positions": len(obs),
        "paired_prices": int(traded.price_gap.notna().sum()),
        "maximum_price_gap": float(traded.price_gap.max()),
        "raw_vendor_gap": int(((known.quoted - known.vendor).abs() > 0.01 * known.quoted.abs()).sum()),
        "dual_paths": len(known),
        "chain_gap_above_one": int(((known.quoted - known.other).abs() > 0.01 * known.quoted.abs()).sum()),
        "dividend_observations": len(div),
        "dividend_verified": int(div.verified.sum()),
        "filing_verifications": int(div.filing.ne("").sum()),
        "missing_macro": int(macro.change.isna().sum()),
        "economic_inputs": len(macro),
        "public_hashes": hashes(payload),
        "source_index": digest_text(HOME / "publications.tsv"),
    }


def digest_text(path):
    return hashlib.sha256(path.read_text(encoding="utf8").encode("utf8")).hexdigest()


def read_bundle(decisions_only=False):
    lock = json.loads(LOCK.read_text(encoding="utf8"))
    index = lock["public_hashes"].copy()
    if decisions_only:
        index.pop("horizons")
    payload = {key: (PROOF / (key + ".json.gz")).read_bytes() for key in index}
    if hashes(payload) != index or lock["source_index"] != digest_text(HOME / "publications.tsv"):
        raise ValueError("离线输入或发布目录变更")
    return payload, lock


def write_local(full, t):
    full.mkdir(exist_ok=True, parents=True)
    for k, f in t.items():
        f.to_parquet(full / (k + ".parquet"), index=False)


def publish_tables(t, lock, payload, root):
    from findings07 import findings

    sheets = root / "tables"
    sheets.mkdir(parents=True, exist_ok=True)
    for key, frame in t.items():
        frame.to_csv(sheets / (key + ".csv"), index=False, encoding="utf-8-sig", float_format="%.13g")
    render(t, root / "figures")
    docs = {
        "4-研究结论.md": findings(t, lock),
        "5-完整检验表.md": appendix(t),
        "6-安全边际实验台.html": interactive(t),
        "snapshot.json": json.dumps(lock, ensure_ascii=False, allow_nan=False, indent=2),
    }
    for filename, content in docs.items():
        (root / filename).write_text(content.rstrip() + "\n", encoding="utf8", newline="\n")
    (root / "evidence").mkdir(exist_ok=True)
    for key, buf in payload.items():
        (root / "evidence" / (key + ".json.gz")).write_bytes(buf)


def run(build=False, rebuild=False, online=False, stage=False, publish=False):
    if (rebuild or online) and not build:
        raise ValueError("--online 或 --rebuild 只配合 --build 使用")
    if stage and not build:
        raise ValueError("--stage 只配合 --build 使用")
    if build:
        t = run_study(online, rebuild)
        write_local(BASE, t)
        payload = projection(t)
        lock = record(t, payload)
        clean = replay(payload)
        identical(t, clean)
        if (
            LOCK.is_file()
            and lock["public_hashes"] != json.loads(LOCK.read_text(encoding="utf8"))["public_hashes"]
        ):
            raise ValueError("与已发布口径不一致，请在 data/analysis 核对，不覆盖已有快照")
        if stage:
            print("完整计算、派生复算与逐项校验完成。仅写入本机 data/analysis")
            return
    else:
        payload, lock = read_bundle()
        clean = replay(payload)
    DATA.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=DATA) as temp:
        root = Path(temp)
        publish_tables(clean, lock, payload, root)
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            target = DATA / "results" / rel
            target.parent.mkdir(exist_ok=True, parents=True)
            p.replace(target)
            if publish and rel.parts[0] != "tables":
                release = HOME / rel
                release.parent.mkdir(exist_ok=True, parents=True)
                release.write_bytes(target.read_bytes())
    print("验证完成", len(clean["signals"]), "个信号记录", len(clean["outcomes"]), "个持有窗口")
    print(
        clean["thresholds"]
        .query("month==9 and rule in ('常态全体','至少30%')")[
            ["years", "rule", "n", "cohorts", "annual", "loss", "persistent"]
        ]
        .round(5)
        .to_string(index=False)
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", action="store_true", help="本地原始数据和规范化档案上的完整回测")
    ap.add_argument("--rebuild", action="store_true", help="重新解析归档和财报")
    ap.add_argument("--online", action="store_true", help="允许初始化缺失的公开资料")
    ap.add_argument("--stage", action="store_true", help="只计算校验，不生成发布材料")
    ap.add_argument("--publish", action="store_true", help="更新 Lab 07 的文档、派生参数与图")
    run(**vars(ap.parse_args()))
