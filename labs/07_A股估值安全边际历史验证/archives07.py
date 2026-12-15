"""Lab 07 公开研究快照。校验后只解析数据记录，不安装或运行归档内程序。"""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HOME = Path(__file__).resolve().parent
DATA = HOME / "data"
RAW = DATA / "raw"
SOURCES = {
    "bars": (
        "https://github.com/noblechang/a-share-data/releases/download/FREE_DATA_v0/a-share-raw-v0.tar",
        927546368,
        "9e5d9d7386f695f5b255b4d44adb435aec410c5df4276f8db44be111deed0d35",
    ),
    "financial": (
        (
            "https://huggingface.co/datasets/joshuaxql/qlib_data/resolve/"
            "ee0fa6b2299cb5e927d2df491888c84f6c9c027a/cn_data.zip"
        ),
        883089271,
        "50d6fbb35634eb858f0e665e4811cbcbdcaccfba1d1e0084e8b7227deae17757",
    ),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive(key, online=False):
    url, size, expected = SOURCES[key]
    dest = RAW / url.rsplit("/", 1)[1]
    if dest.is_file():
        if dest.stat().st_size != size or digest(dest) != expected:
            raise ValueError(f"归档摘要不匹配 {key}")
        return dest
    if not online:
        raise FileNotFoundError(f"缺少归档 {key}")
    RAW.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    # 只对公开的大归档使用固定字节区间，门户行情和报表另走串行限速路径。
    block = 2 * 1024**2
    log = part.with_suffix(".ranges")
    if not log.exists() or not part.exists():
        prefix = part.stat().st_size if part.exists() else 0
        log.write_text(str(prefix) + "\n", encoding="ascii")
    stored = [int(line) for line in log.read_text(encoding="ascii").splitlines()]
    prefix = stored[0]
    part.touch(exist_ok=True)

    def transfer(start):
        stop = min(size, start + block)
        for attempt in range(5):
            try:
                r = subprocess.run(
                    [
                        "curl",
                        "-q",
                        "--silent",
                        "--location",
                        "--fail",
                        "--max-time",
                        "130",
                        "--range",
                        f"{start}-{stop - 1}",
                        "-w",
                        "%{http_code}",
                        url,
                    ],
                    capture_output=True,
                    timeout=140,
                    check=False,
                )
                if r.stdout[-3:] in (b"403", b"429"):
                    raise RuntimeError(f"归档服务拒绝请求 {key}")
                if r.returncode or r.stdout[-3:] != b"206" or len(r.stdout) != stop - start + 3:
                    raise ValueError("分块长度不符")
                with part.open("r+b") as f:
                    f.seek(start)
                    f.write(r.stdout[:-3])
                    f.flush()
                    os.fsync(f.fileno())
                return start
            except (subprocess.TimeoutExpired, ValueError):
                if attempt >= 4:
                    raise RuntimeError(f"网络异常，已保存分块 {key}") from None
                time.sleep(3 * (attempt + 1))

    blocks = list(range(prefix, size, block))
    # 末段含文件目录和元数据。
    pending = [x for x in blocks if x not in stored[1:]]
    failed = []
    with ThreadPoolExecutor(max_workers=4) as executor, log.open("a", encoding="ascii") as fh:
        futures = [executor.submit(transfer, n) for n in pending]
        for count, task in enumerate(as_completed(futures), 1):
            try:
                offset = task.result()
            except (ValueError, RuntimeError) as exc:
                failed.append(str(exc))
                continue
            fh.write(str(offset) + "\n")
            fh.flush()
            if count == 1 or count % 8 == 0:
                print(key, count, "/", len(pending), flush=True)
    if failed:
        raise RuntimeError(f"{key} 的 {len(failed)} 段未取得，已保存其余进度。{failed[0]}")
    if part.stat().st_size != size or digest(part) != expected:
        raise ValueError(f"下载未通过校验 {key}")
    part.replace(dest)
    return dest
