"""可选采证程序。从单份银行原始报告中提取表列，完全不接触行情或回测结果。"""

from __future__ import annotations

import re
import unicodedata

import pandas as pd
from base08 import HOME, LOCAL, RAW, sha
from collect08 import pdf_path

METRICS = {"npl": "NONPERLOAN", "cover": "BLDKBBL", "capital": "NEWCAPITALADER"}
LABELS = {
    "npl": r"不良贷款(?:率|比率|比例|占比)|不良贷款余额占(?:贷款总额|比)",
    "cover": r"(?:贷款)?拨备覆盖率|(?:贷款|贷款损失|贷款减值)准备(?:金)?(?:对|与|占|/|除以)不良贷款(?:余额)?(?:比率|比例)?|贷款损失准备充足率及拨备覆盖率",
    "capital": r"(?<!级)(?<!心)(?<!层)(?<!性)(?<!加)(?<!1)(?<!一)资本充足率",
}
LIMITS = {"npl": (0.05, 8), "cover": (50, 1200), "capital": (6, 40)}
SIGNED = re.compile(r"[≥≤]|[<>]=?")
NUMBER = re.compile(r"(?<![\d.])\d{1,4}\.\d{1,5}(?![\d.])")


def compact_line(line):
    text = unicodedata.normalize("NFKC", line).replace("﹪", "%")
    text = text.translate(str.maketrans("貸撥備覆蓋資級團並集餘額與", "贷拨备覆盖资级团并集余额与"))
    text = re.sub(r"(?<=\d)[ \t\u3000]+(?=\d)", "|", text)
    return re.sub(r"[ \t\u3000]", "", text)


def candidates(line):
    """当期列在表头左侧，剔除监管标准列与脚注。候选选择独立于复核源。"""
    text = compact_line(line)
    for name, pattern in LABELS.items():
        for match in re.finditer(pattern, text):
            before = text[: match.start()]
            if name == "npl" and re.search("准备|拨备|贷款占|贷款对", before[-8:]):
                continue
            if name == "cover" and re.search(r"逾期|90天|关注|流动性", before[-12:]):
                continue
            if name == "capital" and re.search(r"(?:核心|一级|一级资本|附属|级|杠杆|TIER1)$", before[-8:]):
                continue
            tail = text[match.end() :]
            if not tail:
                continue
            tail = re.sub(r"^(?:[（(](?:注?\d*|%|注\d+|集团|合并|并表)[）)]|%|注\d+|[¹²³])+", "", tail)
            tail = re.sub(r"^(?:≥|≤|>|<|<=|>=)=?\d+(?:\.\d+)?%?", "", tail)
            first = NUMBER.search(tail)
            if first is None or first.start() > 14:
                continue
            head = tail[: first.start()]
            if re.search(
                r"上升|下降|变化|增长|提高|增加|较|减少|同比|限额|[=<>≥≤+\-]|个百分点|[;。]|为止|去年", head
            ):
                continue
            v = float(first[0])
            lo, hi = LIMITS[name]
            if not (lo <= v <= hi):
                continue
            whole = NUMBER.findall(text[match.end() :])
            label = not before or bool(
                re.fullmatch(r"[0-9()、.\-/①②]+|.*(?:其中:|集团|并表|本集团|本行|合并|比例:)", before)
            )
            if not label and "%" not in tail[first.end() : first.end() + 3] and len(whole) < 2:
                continue
            score = 3 * int(label) + 2 * int(len(whole) > 1) + int(len(whole) > 2) + int(first.start() <= 2)
            yield name, v, score


def find_values(pages):
    seen = {k: [] for k in METRICS}
    for page, text in pages:
        lines = [s.strip() for s in text.splitlines() if s.strip()]
        for i, line in enumerate(lines):
            # PDF 表头和脚注可能另占一行。只连接紧随指标名称的纯数字列。
            if re.search("率|比例", line) and not NUMBER.search(line):
                for nxt in lines[i + 1 : i + 3]:
                    if not re.match(r"^[\d%≥≤(]", nxt):
                        break
                    line += " " + nxt
                    if NUMBER.search(nxt):
                        break
            for k, v, rank in candidates(line):
                seen[k].append((v, page, rank))
    out = {}
    for k, items in seen.items():
        if items:
            v, p, _ = max(items, key=lambda a: (a[2], -a[1]))
            out[k] = v
            out[k + "_page"] = p
            out[k + "_choices"] = len({x[0] for x in items})
    return out


def read_pages(path, limit=42):
    folder = LOCAL / "text"
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / (path.stem + "-" + sha(path.read_bytes())[:16] + f"-{limit}.txt.gz")
    import gzip

    if cache.is_file():
        return list(enumerate(gzip.decompress(cache.read_bytes()).decode("utf8").split("\f"), 1))
    import pypdfium2 as pdf

    pages = []
    with pdf.PdfDocument(path) as book:
        for i in range(min(limit, len(book))):
            p = book[i]
            layer = p.get_textpage()
            pages.append(layer.get_text_bounded().replace("\f", ""))
            layer.close()
            p.close()
    cache.write_bytes(gzip.compress("\f".join(pages).encode("utf8"), mtime=0))
    return list(enumerate(pages, 1))


def extract(catalog):
    lines = []
    for r in catalog.itertuples():
        path = RAW / (pdf_path(r) + ".pdf")
        if path.is_file():
            pages = read_pages(path)
            out = find_values(pages)
            lines.append(dict(code=r.code, period=r.period, sha256=sha(path.read_bytes()), **out))
    if not lines:
        raise FileNotFoundError("银行报告未就绪")
    return pd.DataFrame(lines)


def proof(catalog, parsed):
    fixes = pd.read_csv(HOME / "bank_review.tsv", sep="\t")
    if fixes.duplicated(["code", "period", "field"]).any():
        raise ValueError("重复的银行核对记录")
    result = parsed.copy()
    for r in fixes.itertuples():
        ix = result.code.eq(r.code) & result.period.eq(r.period)
        if ix.sum() != 1 or r.field not in METRICS or r.page < 1:
            raise ValueError("查不到待核对的报告")
        result.loc[ix, [r.field, r.field + "_page"]] = [r.value, r.page]
    extra = pd.read_csv(HOME / "supplements.tsv", sep="\t").rename(columns={"url": "source"})
    extra["sha256"] = [sha((RAW / "supplement" / (k + ".pdf")).read_bytes()) for k in extra.file]
    keys = ["code", "period", "released", "source", "title"]
    keep = ["code", "period", "sha256", *METRICS, *(k + "_page" for k in METRICS)]
    return (
        pd.concat([catalog[keys], extra[keys]], ignore_index=True),
        pd.concat([result[keep], extra[keep]], ignore_index=True),
    )


def reconcile(docs, parsed, em):
    main = em[["SECUCODE", "REPORT_DATE", "NOTICE_DATE", *METRICS.values()]].copy()
    main["period"] = main.REPORT_DATE.str[:10]
    main["code"] = main.SECUCODE
    f = docs.merge(parsed, on=["code", "period"], how="left", validate="one_to_one")
    f = f.merge(main, on=["code", "period"], how="left", validate="one_to_one")
    for k, field in METRICS.items():
        f[k + "_gap"] = (f[k] - f[field]).abs() / f[k].abs()
        f[k + "_ok"] = f[k + "_gap"].le(0.01)
    return f


def certified(path=LOCAL / "bank_audit.csv"):
    """原始披露给出信号值和可见日。第三方资料只报告与原文的误差。"""
    f = pd.read_csv(path)
    checks = pd.read_csv(HOME / "bank_supplemental_checks.tsv", sep="\t")
    f = f.merge(checks, on=["code", "period"], how="left", suffixes=("", "_check"), validate="one_to_one")
    for k in METRICS:
        alternative = (f[k] - f[k + "_check"]).abs() / f[k].abs()
        f[k + "_accepted"] = f[k + "_ok"] | alternative.le(0.01)
        if (f[k].notna() & ~f[k + "_accepted"]).any():
            raise ValueError("银行原文仍缺核对 " + k)
    for c in ["period", "released"]:
        f[c] = pd.to_datetime(f[c])
    if not (f.released >= f.period).all():
        raise ValueError("发布日期早于期间")
    if not f.source.str.startswith(("https://static.cninfo.com.cn/", "https://www.hkexnews.hk/")).all():
        raise ValueError("公告来源错误")
    return f


def publish_bank(f):
    cols = [
        "code",
        "period",
        "released",
        "source",
        "sha256",
        "npl",
        "npl_page",
        "cover",
        "cover_page",
        "capital",
        "capital_page",
        "NONPERLOAN",
        "BLDKBBL",
        "NEWCAPITALADER",
        "reference",
    ]
    listed = f[cols].copy()
    for k in METRICS:
        listed[k + "_page"] = listed[k + "_page"].astype("Int64")
    listed["reference"] = listed.reference.fillna("—")
    return listed.to_csv(index=False, sep="\t", lineterminator="\n", float_format="%.6g")


def audit():
    catalog = pd.read_csv(LOCAL / "catalog.csv")
    rows = extract(catalog)
    em = pd.read_parquet(LOCAL / "extra/MAINFINADATA.parquet")
    if len(catalog) != len(rows):
        raise ValueError("存在尚未取得的原始公告")
    rows.to_csv(LOCAL / "first_pass.csv", index=False)
    docs, corrected = proof(catalog, rows)
    f = reconcile(docs, corrected, em)
    f = f.sort_values(["code", "period"]).reset_index(drop=True)
    f.to_csv(LOCAL / "bank_audit.csv", index=False, encoding="utf-8-sig")
    present = f[f.sha256.notna()]
    print("已读取银行原文", len(present), "待核验", len(f) - len(present))
    for k, field in METRICS.items():
        fail = present[~present[k + "_ok"]]
        print(k, "需额外旁证或缺值", len(fail))
        if len(fail):
            print(fail[["code", "period", k, field, k + "_page"]].head(8).to_string(index=False))


if __name__ == "__main__":
    audit()
