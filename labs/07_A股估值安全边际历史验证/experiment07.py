"""整合历史估值和股东财富回放。先冻结每期市值与因子，再开未来窗口。"""

from __future__ import annotations

import zipfile

import numpy as np
import pandas as pd
from aftermarket07 import otc_panel, quote_stress
from archives07 import archive
from audit07 import (
    aligned_windows,
    attrition,
    composition,
    exit_review,
    industry_draws,
    liquidity,
    omit_issuer,
    placement_stress,
    position_audit,
    transition,
)
from economy07 import available, observations
from events07 import SWAPS, event_totals
from feeds07 import collect_sina, rates, share_history
from fundamentals07 import Reports, east, sino, validate_panel
from history07 import END, PANEL, financial_panel, prepare_archives, regulator_panel
from outcomes07 import batch_results, compare_batches, equal_cohorts, remaining_loss
from references07 import curve_checks, indices
from residual07 import value
from returns07 import Paths
from selection07 import Prices, screen, share_events
from signals07 import as_business, generate

COSTS = {
    "高折现率": {"shift": 0.01},
    "低折现率": {"shift": -0.01},
    "固定10%": {"required": 0.10},
    "无短期外部": {"enabled": frozenset(["资金占用"])},
    "悲观价值": {"scenario": "悲观"},
    "统一利率": {"rate": 0.03},
}


def normalise_market(online=False, rebuild=False):
    if rebuild or not all(
        (PANEL / name).exists()
        for name in ["basic.parquet", "sectors.parquet", "schedule.parquet", "quotes.npz", "check.npz"]
    ):
        prepare_archives(online)
    basic = pd.read_parquet(PANEL / "basic.parquet")
    sectors = pd.read_parquet(PANEL / "sectors.parquet")
    schedule = pd.read_parquet(PANEL / "schedule.parquet")
    prices = Prices.load()
    history = share_events(share_history(online))
    reg = (
        regulator_panel(online)
        if rebuild or not (PANEL / "regulator.parquet").exists()
        else pd.read_parquet(PANEL / "regulator.parquet")
    )
    selected, counts, bj, all_codes = screen(
        prices, basic, sectors, history, schedule.signal.unique(), reg, online
    )
    print("市场观察", len(counts), "期，交易资格", int(selected.entered.sum()), flush=True)
    return prices, basic, schedule, history, selected, counts, bj, all_codes


def fundamentals(codes, online=False, rebuild=False):
    existing = PANEL / "portal.parquet"
    qlib = PANEL / "financial.parquet"
    if (
        not rebuild
        and existing.exists()
        and qlib.exists()
        and set(codes).issubset(pd.read_parquet(existing, columns=["code"]).code)
    ):
        return pd.read_parquet(existing), pd.read_parquet(qlib)
    if online:
        for k in ("gjzb", "fzb", "llb"):
            collect_sina(codes, k)
    em, problem = east(codes, online)
    sn = sino(codes, online)
    pd.DataFrame(problem, columns=["code", "table", "reason"]).to_csv(
        PANEL / "missing.csv", encoding="utf-8-sig", index=False
    )
    records, excluded = validate_panel(pd.concat([sn, em], ignore_index=True))
    excluded.to_csv(PANEL / "excluded.csv", index=False, encoding="utf-8-sig")
    with zipfile.ZipFile(archive("financial", online)) as z:
        pit = financial_panel(z, codes)
    records.to_parquet(existing, index=False)
    pit.to_parquet(qlib, index=False)
    return records, pit


def variants(signals, deltas):
    x = signals.copy()
    for col in COSTS:
        x[col] = np.nan
    changes = {
        pd.Timestamp(key): frame.set_index("field").change.to_dict() for key, frame in deltas.groupby("date")
    }
    for row in x[x.margin.notna()].itertuples():
        b = as_business(row)
        scores = changes[row.signal] if row.signal.year >= 2015 else {c: 0.0 for c in deltas.field.unique()}
        for name, kwargs in COSTS.items():
            params = {"rate": row.rf, **kwargs}
            val, _ = value(b, scores, **params)
            x.at[row.Index, name] = 1 - row.price / val["value"]
    return x


def historical_windows(screened, signs, schedule, prices, benchmark, events, basic, otc, rights=None):
    keys = ["code", "signal"]
    stocks = screened[screened.entered][
        keys + ["buy_price", "known_cap", "market_total", "cap", "conflict", "method_gap", "price_gap"]
    ]
    pending = stocks.merge(signs, on=keys, how="left", validate="one_to_one")
    pending["status"] = pending.status.fillna("暂缓")
    pending["model"] = pending.model.fillna("未映射")
    pending["sector"] = pending.sector.fillna("未映射")
    delist = basic.set_index("code").delist_date.to_dict()
    segment = Paths(prices, events, delist, rights)
    output = []
    for month in schedule.itertuples():
        indices = benchmark.loc[month.exit] / benchmark.loc[month.entry]
        blk = pending[pending.signal.eq(month.signal)]
        for c in blk.itertuples():
            r = segment.assess(c.code, month.entry, month.exit)
            later = segment.assess(c.code, month.entry, month.exit, delay=1)
            marked, mark_day = quote_stress(
                segment.get(c.code),
                prices.days.get_loc(month.entry),
                prices.days.get_loc(month.exit),
                prices.days,
                c.code,
                otc,
            )
            # 命名元组会把“固定10%”等列重命名为位置字段。原始列名来自表本身。
            base = blk.loc[c.Index].to_dict()
            out = dict(
                **base,
                month=month.month,
                years=month.years,
                entry=month.entry,
                exit=month.exit,
                csi_total=indices.H00300,
                all_total=indices.H00985,
                csi_price=indices["000300"],
                otc=marked,
                otc_day=mark_day,
                plus_one=later["terminal"] if later else np.nan,
                delayed_peak=later["peak12"] if later else np.nan,
                **r,
            )
            output.append(out)
    actions = []
    for code in sorted(set(pending.code) | {evt.instrument for evt in SWAPS.values()}):
        actions.extend(segment.get(code).notes)
    return pd.DataFrame(output), pd.DataFrame(actions)


def validate(tables):
    o, s, sc = tables["outcomes"], tables["signals"], tables["screened"]
    if o.duplicated(["code", "signal", "years"]).any() or s.duplicated(["code", "signal"]).any():
        raise ValueError("证券和入场批次重复")
    if not (o.cap > 500).all() or not ((o.entry > o.signal) & (o.exit > o.entry)).all():
        raise ValueError("门槛或买入时点错误")
    if not np.allclose(o.price, o.cap * 1e8 / o.shares, atol=1e-5):
        raise ValueError("市值和股数不匹配")
    if (o.exit.dt.year - o.entry.dt.year != o.years).any() or (o.exit.dt.month != o.entry.dt.month).any():
        raise ValueError("持有期不完整")
    if not (o.exit <= END).all():
        raise ValueError("超过研究截止日")
    bounds = s[s.margin.notna()]
    for k in ("last_disclosure", "macro_date", "rate_date"):
        sample = bounds[bounds.signal.dt.year >= 2015] if k == "macro_date" else bounds
        if not (sample[k] < sample.signal).all():
            raise ValueError("信息日期越界 " + k)
    if not np.allclose(1 - bounds.price / bounds.reference, bounds.margin):
        raise ValueError("安全边际口径错误")
    if not np.isfinite(o[["terminal", "last_mark", "drawdown", "peak12", "peak24", "quoted", "other"]]).all(
        axis=None
    ):
        raise ValueError("未来路径缺值")
    if not ((o.terminal >= 0) & (o.drawdown <= 0) & (o.drawdown >= -1) & (o.peak12 <= o.peak24)).all():
        raise ValueError("净值或回撤不合法")
    if (o.terminal.eq(0) & ~o.unknown).any() or (o.unknown & o.terminal.gt(0)).any():
        raise ValueError("零回收压力情景误用")
    if not (sc.loc[sc.entered, "over"] & sc.loc[sc.entered, "buyable"]).all():
        raise ValueError("不合资格的证券进入样本")
    if tables["rates"].diff_bp.abs().max() > 0.51:
        raise ValueError("国债收益率校验不通过")
    if not set(o.loc[o.exchanged, "code"]).issubset(SWAPS):
        raise ValueError("后继代码未核准")
    if not (o.no_rights.between(0, o.terminal) & o.no_rights_peak.between(0, o.peak12)).all():
        raise ValueError("放弃配股的压力情景与主路径矛盾")
    if not np.allclose(o.loc[o.placements.eq(0), "no_rights"], o.loc[o.placements.eq(0), "terminal"]):
        raise ValueError("无配股时现金分红不应受到影响")


def evaluate(outcomes):
    standard = outcomes[outcomes.signal.dt.year >= 2015]
    by, ic = batch_results(standard)
    extra = outcomes[outcomes.month.eq(9)].copy()
    extra["margin"] = extra["无短期外部"]
    earlier, _ = batch_results(extra)
    earlier = earlier[earlier.rule.isin(["至少30%", "常态全体"])]
    return {
        "batches": by,
        "rank_ic": ic,
        "thresholds": equal_cohorts(by),
        "windows": aligned_windows(by),
        "positions": position_audit(standard),
        "concentration": composition(standard),
        "liquidity": liquidity(standard),
        "transition": transition(standard),
        "omit": omit_issuer(standard),
        "subscriptions": placement_stress(standard),
        "exits": exit_review(standard),
        "tail": attrition(standard),
        "randomized": industry_draws(standard),
        "comparisons": compare_batches(by),
        "repair": remaining_loss(standard),
        "earlier": earlier,
    }


def run_study(online=False, rebuild=False):
    prices, basic, plan, events, selected, counts, bj, universe = normalise_market(online, rebuild)
    codes = sorted(selected.loc[selected.entered, "code"].unique())
    print("需要财务核验的证券", len(codes), flush=True)
    portal, pit = fundamentals(codes, online, rebuild)
    store = Reports(portal, pit)
    economic = observations(online)
    deltas = pd.concat(
        [available(economic, d) for d in sorted(plan.signal.unique()) if d.year >= 2015], ignore_index=True
    )
    curves = curve_checks(plan.signal.unique(), online)
    benchmark = indices(prices.days, online)
    valuations = generate(selected[selected.entered], store, deltas, rates(online), events)
    valuations = valuations.merge(
        selected[["signal", "code", "supplement", "prior_label"]],
        on=["signal", "code"],
        how="left",
        validate="one_to_one",
    )
    signals = variants(valuations, deltas)
    print("估值结果", signals.reason.value_counts().to_dict(), flush=True)
    cash = event_totals(codes, online)
    changes = share_history(online)
    otc = otc_panel(changes, online)
    rights = subscription_dates(changes)
    outcomes, notes = historical_windows(selected, signals, plan, prices, benchmark, cash, basic, otc, rights)
    tables = dict(
        signals=signals,
        outcomes=outcomes,
        screened=selected,
        market_counts=counts,
        beijing=bj,
        calendar=plan,
        market_full=universe,
        dividends=cash,
        adjustments=notes,
        macro=deltas,
        rates=curves,
        otc=otc,
        **evaluate(outcomes),
    )
    validate(tables)
    return tables


def subscription_dates(changes):
    placed = changes.loc[changes.CHANGE_REASON.str.contains("配售A股", na=False)]
    return {
        code: pd.to_datetime(group.END_DATE).drop_duplicates().tolist()
        for code, group in placed.groupby("SECUCODE")
    }
