"""Lab 02 的历史行业选样和当日收盘刷新规则。"""

import json
from datetime import date, time
from pathlib import Path
from tempfile import mkdtemp

import pandas as pd


HISTORICAL_DATE = date(2026, 7, 29)


def historical_selection(lab_dir: Path):
    directory = lab_dir / "snapshots" / HISTORICAL_DATE.isoformat()
    data = json.loads((directory / "industry_selection.json").read_text(encoding="utf-8"))
    if data["snapshot_date"] != HISTORICAL_DATE.isoformat():
        raise ValueError("历史快照日期与固定研究截止日不符")
    top10 = pd.DataFrame(data["industries"])
    if (top10["market_cap_rank"].tolist() != list(range(1, 11))
            or not top10["industry_code"].is_unique
            or not top10["total_mcap_yi"].is_monotonic_decreasing):
        raise ValueError("历史选样的排名、证券代码或市值顺序异常")
    return top10, data["top10_share"]


def check_collection_time(target: date, observed_at: pd.Timestamp) -> None:
    observed = observed_at.tz_convert("Asia/Shanghai")
    if observed.date() != target or observed.time() < time(15) or target.weekday() >= 5:
        raise ValueError(f"实时成分只能在目标日 {target} 收盘后采集，实际采集时间 {observed}")


def refresh_directory(lab_dir: Path, target: date, observed_at: pd.Timestamp) -> Path:
    check_collection_time(target, observed_at)
    parent = lab_dir / "data" / "refresh" / target.isoformat()
    parent.mkdir(parents=True, exist_ok=True)
    return Path(mkdtemp(prefix=observed_at.strftime("%H%M%S-"), dir=parent))


def validate_market_snapshot(target, included_dates, quote_times, observed_at):
    check_collection_time(target, observed_at)
    included = pd.to_datetime(included_dates, errors="coerce")
    if included.empty or included.isna().any() or (included.dt.date > target).any():
        raise ValueError("成分计入日期缺失或晚于目标日")
    times = pd.to_datetime(quote_times, format="%Y%m%d%H%M%S", errors="coerce")
    if (times.empty or times.isna().any() or (times.dt.date != target).any()
            or (times.dt.time < time(15)).any()):
        raise ValueError(f"腾讯行情时间与 {target} 收盘快照不一致")
