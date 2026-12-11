"""校验银行股研究已发布输入。哈希保留 UTF-8 BOM，统一 CSV 换行为 LF。"""

import hashlib
import json
from pathlib import Path


INPUT_FILES = ("stock_prices.csv", "dividends.csv", "csi_indices.csv", "repo_204001.csv")


def validate_snapshot_files(directory: Path, manifest: dict):
    expected = manifest.get("sha256_lf", {})
    for name in INPUT_FILES:
        if name not in expected:
            raise ValueError(f"已发布清单缺少 {name} 的内容校验值")
        path = directory / name
        if not path.is_file():
            raise FileNotFoundError(f"缺少 {name}，请先运行 bank-dca-fetch 重建固定快照")
        digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if digest != expected[name]:
            raise ValueError(f"{name} 内容与已发布快照不一致（SHA-256 {digest}）")


def load_manifest(directory: Path) -> dict:
    return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
