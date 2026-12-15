"""实验执行。先冻结全部投资组合，再读取历史结果。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from book08 import plans
from diagnostics08 import audit_results
from evidence08 import PUBLIC, baseline_check, read_inputs, when_scored
from measure08 import evaluate, horizons, summarise
from property08 import current_window, follow_property, scenarios


def freeze_orders(folder=PUBLIC):
    primary, aux, _meta = read_inputs(folder)
    baseline_check(primary)
    decisions = when_scored(primary, aux)
    choices = plans(decisions)
    series = pd.read_csv(folder / "property.tsv", sep="\t", parse_dates=["published"])
    extras = scenarios(choices, series)
    credit = pd.DataFrame([current_window(series, d) for d in sorted(primary.signal.unique())])
    return decisions, choices, extras, credit


def run(folder=PUBLIC, draws=4000):
    decisions, choices, extras, credit = freeze_orders(folder)
    forward = horizons()
    batch, positions = evaluate(choices, forward)
    post, all_dev = follow_property(extras, forward)
    result = {
        "decisions": decisions,
        "batches": batch,
        "positions": positions,
        "summary": summarise(batch),
        "property": post,
        "developers": all_dev,
        "credit": credit,
        **audit_results(batch, positions, draws=draws),
    }
    check(result)
    return result


def check(t):
    main = t["summary"].query("month==9").set_index(["cut", "years", "rule"])
    decisions = t["decisions"]
    pos = t["positions"]
    groups = t["batches"]
    if (
        decisions.duplicated(["signal", "code"]).any()
        or pos.duplicated(["years", "signal", "cut", "code"]).any()
    ):
        raise ValueError("重复持仓")
    if groups.duplicated(["years", "signal", "cut", "rule"]).any():
        raise ValueError("重复组合")
    if len(decisions) != 4085 or not (decisions["asof"] < decisions.signal).all():
        raise ValueError("时点错误")
    if not ((pos.keep <= pos.base) & (~pos.pb_clean | pos.score.lt(2))).all():
        raise ValueError("选股关系错误")
    if not (pos.keep == (pos.base & pos.score.lt(2))).all():
        raise ValueError("主剔除规则被替换")

    def counts(tag):
        return pos[pos[tag]].groupby(["signal", "years", "cut", "sector"]).size().sort_index()

    for left, right in [("base", "pb_before"), ("keep", "pb"), ("keep", "pb_clean")]:
        if not counts(left).equals(counts(right)):
            raise ValueError("行业、家数、时点不匹配")
    for c, h, n, annual, risk in [
        (20, 3, 155, 0.081357997, 0.047753705),
        (30, 3, 128, 0.072542804, 0.017397055),
        (20, 5, 99, 0.087709813, 0.032763533),
        (30, 5, 81, 0.082444022, 0.0),
    ]:
        a = main.loc[(c, h, "base")]
        b = main.loc[(c, h, "keep")]
        np.testing.assert_allclose([a.positions, a.annual, a.risk], [n, annual, risk], rtol=0, atol=1e-8)
        if a.cohorts != 12 - h or b.positions > a.positions:
            raise ValueError("主窗口个数错误")
        logs = t["cash"]
        log = logs[logs.cut.eq(c) & logs.years.eq(h)]
        np.testing.assert_allclose(main.loc[(c, h, "cash"), "total"] - a.total, log.net.mean(), atol=1e-12)
        for r in t["simulation"].query("cut==@c and years==@h").itertuples():
            np.testing.assert_allclose(r.real, b[r.metric], atol=1e-12, rtol=0)
    for r in t["hit"].query("method=='keep' and month==9").itertuples():
        if r.caught + r.missed != r.cases or r.n + r.kept != r.total:
            raise ValueError("命中统计分母不闭合")
    attr = t["attribution"]
    np.testing.assert_allclose(attr.within + attr.sector, attr.gap, atol=1e-12, rtol=0)
    for r in t["property"][t["property"].test.isin(["keep", "raw"])].itertuples():
        test = main.loc[(r.cut, r.years, "base" if r.test == "raw" else "keep")]
        np.testing.assert_allclose(
            [r.risk, r.annual, r.n], [test.risk, test.annual, test.positions], atol=1e-12
        )
    for k in ["risk", "risk20", "risk50", "loss", "cash_share"]:
        if not groups[k].between(-1e-10, 1 + 1e-10).all():
            raise ValueError("非法概率")
    if not (
        (groups.risk <= groups.risk20 + 1e-12)
        & (groups.risk50 <= groups.risk + 1e-12)
        & (groups.risk24 <= groups.risk + 1e-12)
    ).all():
        raise ValueError("亏损严重程度嵌套错误")
