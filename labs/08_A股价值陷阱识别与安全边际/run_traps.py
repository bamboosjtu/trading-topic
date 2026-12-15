"""Lab 08 入口。默认仅在 data/results 下重放；完整证据核对不自动修改已发布输入。"""

from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

from bank08 import audit
from base08 import HOME, LOCAL
from charts08 import render
from evidence08 import PUBLIC, prepare
from explore08 import interactive
from report08 import appendix, findings
from study08 import run


def publish_tables(t, folder):
    folder.mkdir(exist_ok=True, parents=True)
    tables = folder / "tables"
    tables.mkdir(exist_ok=True)
    for k, frame in t.items():
        frame.to_csv(tables / (k + ".csv"), index=False, encoding="utf-8-sig", float_format="%.13g")
    render(t, folder / "figures")
    for filename, text in [
        ("4-研究结论.md", findings(t)),
        ("5-完整检验表.md", appendix(t)),
        ("6-价值陷阱实验台.html", interactive(t)),
    ]:
        (folder / filename).write_text(text.rstrip() + "\n", encoding="utf8", newline="\n")


def confirm(directory):
    for file in PUBLIC.iterdir():
        other = directory / file.name
        if not other.is_file():
            raise ValueError("重建文件缺失 " + file.name)
        if file.suffix == ".gz":
            same = file.read_bytes() == other.read_bytes()
        else:
            same = file.read_text(encoding="utf8") == other.read_text(encoding="utf8")
        if not same:
            raise ValueError("重建结果变更，核对变动前不覆盖 " + file.name)


def execute(rebuild=False, publish=False):
    LOCAL.mkdir(exist_ok=True)
    if rebuild:
        from collect08 import cn_catalog, pull_em

        cn_catalog(False)
        pull_em(False)
        audit()
        work = LOCAL / "recreated"
        prepare(work)
        confirm(work)
        print("完整财务重建、逐字段快照及资料摘要核对通过", flush=True)
    result = run()
    with tempfile.TemporaryDirectory(dir=LOCAL) as temp:
        folder = Path(temp)
        publish_tables(result, folder)
        for file in folder.rglob("*"):
            if not file.is_file():
                continue
            ref = file.relative_to(folder)
            dst = LOCAL / "results" / ref
            dst.parent.mkdir(exist_ok=True, parents=True)
            file.replace(dst)
            if publish and ref.parts[0] != "tables":
                target = HOME / ref
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dst, target)
    print("已核对", len(result["decisions"]), "个常态估值时点。原门槛、筛后、同行低 PB 与同筛低 PB")
    print(
        result["summary"]
        .query("month==9 and rule in ('base','keep','pb','pb_clean')")[
            ["cut", "years", "rule", "positions", "cases", "annual", "loss", "risk"]
        ]
        .round(5)
        .to_string(index=False)
    )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rebuild", action="store_true", help="从本地历史资料重新验证全部证据")
    p.add_argument("--publish", action="store_true", help="同步本 Lab 报告、检验表、交互页面和图")
    execute(**vars(p.parse_args()))
