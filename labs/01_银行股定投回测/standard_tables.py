"""本 Lab 的标准表读写约定。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd


def snapshot_dates(directory: Path):
    manifest = json.loads((directory / "run_manifest.json").read_text(encoding="utf-8"))
    cutoff = pd.Timestamp(manifest["as_of_date"])
    schedule = pd.read_csv(directory / "trading_calendar.csv", parse_dates=["date"])
    if "is_open" in schedule:
        schedule = schedule.loc[schedule["is_open"].eq(1)]
    sessions = pd.DatetimeIndex(schedule["date"]).drop_duplicates().sort_values()
    expected_session(cutoff, sessions)
    return cutoff.date().isoformat(), sessions


def expected_session(as_of_date, sessions: pd.DatetimeIndex):
    cutoff = pd.Timestamp(as_of_date)
    if sessions.empty or sessions.hasnans or not sessions[0] <= cutoff <= sessions[-1]:
        raise ValueError(f"交易日历未覆盖请求截止日 {cutoff.date()}")
    return sessions[sessions.searchsorted(cutoff, side="right") - 1]


def read_symbol_table(path: Path, **kwargs) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype={"symbol": "string"}, **kwargs)
    codes = frame["symbol"].str.strip()
    if not codes.str.fullmatch(r"[0-9]{1,6}", na=False).all():
        raise ValueError(f"{path.name} 含无效证券代码")
    frame["symbol"] = codes.str.zfill(6)
    return frame


def qualified_securities(directory: Path) -> pd.DataFrame:
    info = read_symbol_table(directory / "security_info.csv", parse_dates=["list_date", "manual_review_as_of"])
    quality = read_symbol_table(directory / "quality_report.csv").set_index("symbol")
    if not quality.index.is_unique:
        raise ValueError("质量报告包含重复证券代码")
    flags = quality["BLOCKED_DATA_QUALITY"].map({True: False, False: True})
    eligible = info["symbol"].map(flags).eq(True)
    if not eligible.all():
        blocked = ", ".join(info.loc[~eligible, "symbol"])
        print(f"质量门禁阻断 {blocked}，原因见 quality_report.csv")
    return info.loc[eligible].copy()


def write_parquet(frame: pd.DataFrame, path: Path) -> None:
    with TemporaryDirectory(dir=path.parent) as stage:
        temporary = Path(stage) / path.name
        frame.to_parquet(temporary, index=False)
        temporary.replace(path)
