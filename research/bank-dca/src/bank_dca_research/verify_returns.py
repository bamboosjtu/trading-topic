"""对数据快照和分红/复权口径执行可重复校核。"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from .analysis import (
    build_index_level,
    build_repo_level,
    build_stock_level,
    reconcile_stock_events,
    simulate_fixed_sample,
)
from .data_fetch import STOCKS
from .paths import DATA_DIR
from .snapshot import load_manifest, validate_snapshot_files


def verify_snapshot():
    prices = pd.read_csv(DATA_DIR / "stock_prices.csv", parse_dates=["date"])
    dividends = pd.read_csv(DATA_DIR / "dividends.csv", parse_dates=["date"])
    indices = pd.read_csv(DATA_DIR / "csi_indices.csv", parse_dates=["date"])
    repo = pd.read_csv(DATA_DIR / "repo_204001.csv", parse_dates=["date"])

    checks = []
    for code, name in STOCKS.items():
        stock_prices = prices[prices["code"].astype(str).str.zfill(6) == code]
        stock_dividends = dividends[dividends["code"].astype(str).str.zfill(6) == code]
        if stock_prices.empty or (stock_prices["close"] <= 0).any():
            raise AssertionError(f"{name} 不复权价格缺失或包含非正数")
        if stock_dividends.empty or not (stock_dividends["cash_dividend_per_share"] > 0).any():
            raise AssertionError(f"{name} 没有有效现金分红事件")

        sample_prices, sample_actions, audit = reconcile_stock_events(code, stock_prices, stock_dividends)
        total_level = build_stock_level(sample_prices, sample_actions, True)
        price_level = build_stock_level(sample_prices, sample_actions, False)
        total_daily, total_summary = simulate_fixed_sample(total_level, f"{name} {code} 总回报")
        _, price_summary = simulate_fixed_sample(price_level, f"{name} {code} 价格")
        nav_error = float(
            (total_daily["asset_nav"] - total_daily["strategy_nav"]).abs().max()
        )
        if not np.isfinite(nav_error) or nav_error > 1e-10:
            raise AssertionError(f"{name} 总回报净值与策略净值不一致: {nav_error}")
        if total_summary["xirr_pct"] <= price_summary["xirr_pct"]:
            raise AssertionError(f"{name} 分红再投资没有提高固定样本XIRR")

        checks.append({
            "asset": name,
            "periods": total_summary["periods"],
            "price_rows": len(stock_prices),
            "dividend_events": len(stock_dividends),
            "event_audit": audit,
            "price_only_xirr_pct": price_summary["xirr_pct"],
            "total_return_xirr_pct": total_summary["xirr_pct"],
            "nav_identity_max_error": nav_error,
        })

    for total_code, price_code, name in [
        ("H00300", "000300", "沪深300"),
        ("H00905", "000905", "中证500"),
    ]:
        total_level = build_index_level(indices[indices["code"] == total_code])
        price_level = build_index_level(indices[indices["code"] == price_code])
        _, total_summary = simulate_fixed_sample(total_level, f"{name} {total_code}")
        _, price_summary = simulate_fixed_sample(price_level, f"{name} {price_code}")
        if total_summary["xirr_pct"] <= price_summary["xirr_pct"]:
            raise AssertionError(f"{name}官方全收益指数未高于价格指数")
        checks.append({
            "asset": name,
            "periods": total_summary["periods"],
            "price_rows": len(price_level),
            "dividend_events": "官方全收益指数内含",
            "price_only_xirr_pct": price_summary["xirr_pct"],
            "total_return_xirr_pct": total_summary["xirr_pct"],
            "nav_identity_max_error": 0.0,
        })

    repo_level = build_repo_level(repo)
    _, repo_summary = simulate_fixed_sample(repo_level, "国债逆回购 204001")
    if not repo_level.is_monotonic_increasing:
        raise AssertionError("非负定盘利率构造的逆回购净值不应下降")

    return {
        "status": "passed",
        "fixed_sample": "2020-01 to 2026-07",
        "checks": checks,
        "repo": {
            "periods": repo_summary["periods"],
            "start": repo_level.index.min().strftime("%Y-%m-%d"),
            "end": repo_level.index.max().strftime("%Y-%m-%d"),
            "rows": len(repo_level),
            "assumption": "前一交易日204001定盘利率按实际日历天数计息至下一交易日",
        },
        "adjustment_policy": (
            "银行使用不复权价格加显式税前分红再投资；指数使用官方全收益指数；"
            "不使用前复权价格作为历史买入价。"
        ),
    }


def write_verification(result):
    with TemporaryDirectory(dir=DATA_DIR) as stage:
        path = Path(stage) / "verification.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        path.replace(DATA_DIR / "verification.json")


def main():
    try:
        result = verify_snapshot()
        validate_snapshot_files(DATA_DIR, load_manifest(DATA_DIR))
    except (ValueError, AssertionError, KeyError, OSError) as error:
        write_verification({"status": "failed", "reason": str(error)})
        raise
    write_verification(result)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
