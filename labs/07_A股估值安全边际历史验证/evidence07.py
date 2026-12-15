"""读者检验表全部来自初次回测或等价的离线重放。"""

from __future__ import annotations

import pandas as pd
from events07 import (
    AWARDS,
    COMBINED,
    DIFFERENTIAL,
    NO_DISTRIBUTION,
    OPTIONS,
    SWAPS,
    UNCERTAIN,
)
from outcomes07 import BANDS, CUTS, cutoff_name
from residual07 import ERP, ROUTES, STYLES


def pct(n, d=2):
    return "—" if pd.isna(n) else f"{n:.{d}%}"


def pp(n):
    if pd.isna(n):
        return "—"
    if abs(n) <= 1e-12:
        return "0.00"
    return f"{n * 100:+.3f}" if abs(n) < 0.00005 else f"{n * 100:+.2f}"


def num(v, d=2):
    return "—" if pd.isna(v) else f"{v:,.{d}f}"


def line(items):
    return "| " + " | ".join(str(x).replace("|", "∣") for x in items) + " |"


def table(headers, rows):
    return "\n".join([line(headers), line(["---"] * len(headers)), *(line(r) for r in rows)])


def positions(t, h, rule):
    return t["positions"].set_index(["years", "rule"]).loc[(h, rule)]


def scope(t, h, rule, month=9):
    return t["thresholds"].set_index(["month", "years", "rule"]).loc[(month, h, rule)]


def against(t, h, rule="至少30%", ref="常态全体", month=9):
    return t["comparisons"].set_index(["month", "years", "rule", "against"]).loc[(month, h, rule, ref)]


def batch_panel(t, h, month=9):
    f = t["batches"].loc[lambda z: (z.month == month) & (z.years == h)]
    a = f[f.rule == "至少30%"].set_index("year").sort_index().copy()
    for target, rule in [
        ("base", "常态全体"),
        ("sector", "同行配权"),
        ("cheap", "低PB等量"),
        ("broad", "全池"),
    ]:
        a[target] = f[f.rule == rule].set_index("year").annual
    return a


def thresholds(t):
    out = []
    for h in [3, 5]:
        for rule in ["全池", "常态全体", *[cutoff_name(c) for c in CUTS]]:
            r = scope(t, h, rule)
            out.append(
                [
                    h,
                    rule,
                    int(r.n),
                    f"{int(r.cohorts)}/{int(r.cohorts + r['empty'])}",
                    pct(r.total),
                    pct(r.annual),
                    pct(r.paid_or_cash),
                    pct(r.loss),
                    pct(r.persistent),
                    pct(r.dd50, 1),
                    pct(r.bank, 1),
                ]
            )
    return table(
        [
            "年数",
            "门槛",
            "持仓笔数",
            "有仓/总批次",
            "累计含息",
            "年化",
            "含空仓年化",
            "期末亏损率",
            "严重持续",
            "回撤过半",
            "银行比重",
        ],
        out,
    )


def by_year(t):
    out = []
    for h in [3, 5]:
        for year, r in batch_panel(t, h).iterrows():
            out.append(
                [
                    h,
                    year,
                    int(r.n),
                    pct(r.bank, 1),
                    pct(r.annual),
                    pct(r["base"]),
                    pct(r["broad"]),
                    pct(r["sector"]),
                    pct(r["cheap"]),
                    pct(r.csi_annual),
                    pct(r.broad_annual),
                    pct(r.loss, 1),
                    pct(r.persistent, 1),
                ]
            )
    return table(
        [
            "年数",
            "入场年",
            "入选",
            "银行",
            "30% 组",
            "常态全体",
            "全池",
            "同行配权",
            "等量低 PB",
            "300 全收益",
            "全指全收益",
            "组内亏损",
            "严重持续",
        ],
        out,
    )


def bands(t):
    rows = []
    for h in [3, 5]:
        for tag in BANDS:
            r = scope(t, h, "档" + tag)
            rows.append(
                [
                    h,
                    tag,
                    int(r.n),
                    int(r.cohorts),
                    pct(r.total),
                    pct(r.annual),
                    pct(r.worst),
                    pct(r.best),
                    pct(r.loss, 1),
                    pct(r.persistent, 1),
                    pct(r.bank, 1),
                ]
            )
    return table(
        [
            "年数",
            "互斥安全边际",
            "笔数",
            "有仓批次",
            "累计含息",
            "年化",
            "最差年化",
            "最好年化",
            "期末亏损",
            "严重持续",
            "银行占比",
        ],
        rows,
    )


def comparisons(t, main_only=False):
    rows = []
    for r in t["comparisons"].query("month==9").itertuples(index=False):
        if main_only and (r.rule, r.against) not in {
            ("至少30%", "常态全体"),
            ("至少30%", "全池"),
            ("至少30%", "同行配权"),
            ("可匹配30%", "同行未入选"),
            ("至少30%", "低PB等量"),
            ("至少30%", "同行等量低PB"),
            ("不含金融30%", "不含金融"),
            ("至少5家30%", "常态全体"),
        }:
            continue
        name = {
            "核心次日延迟": "建仓与到期晚一日",
            "全体次日延迟": "晚一日全体",
            "至少5家30%": "30% 且至少 5 家",
            "双源严检30%": "双源严检 30%",
            "高折现率": "成本升 1 点",
            "低折现率": "成本降 1 点",
            "统一利率": "国债固定 3%",
            "固定10%": "股权成本 10%",
        }.get
        rows.append(
            [
                r.years,
                name(r.rule, r.rule),
                name(r.against, r.against),
                int(r.n),
                f"{r.wins}/{r.ties}/{r.cohorts}",
                pct(r.avg),
                pct(r.ref),
                pp(r.delta),
                pp(r.risk_delta),
                pp(r.leave_best),
            ]
        )
    return table(
        [
            "年数",
            "规则",
            "对照",
            "笔数",
            "胜/平/总批次",
            "年化",
            "对照年化",
            "年化差",
            "持续风险差",
            "去最佳后年化差",
        ],
        rows,
    )


def impact_table(t):
    rows = []
    for h in [3, 5]:
        for name in ["全池", "常态全体", *[cutoff_name(x) for x in CUTS], "低PB等量", "同行等量低PB"]:
            r = scope(t, h, name)
            rows.append(
                [h, name, int(r.n), pct(r.shortfall), pct(r.severe_amount), pct(r.loss), pct(r.persistent)]
            )
    return table(
        ["年数", "范围", "持仓笔数", "全部亏损本金占比", "严重持续亏损本金占比", "期末亏损率", "严重持续率"],
        rows,
    )


def ranks(t):
    rows = []
    for (month, h), block in t["rank_ic"].groupby(["month", "years"]):
        rows.append(
            [
                month,
                h,
                len(block),
                *[
                    num(block[col].mean(), 3)
                    for col in ["rank_ic", "within_ic", "pb_ic", "pb_overlap", "partial_ic", "partial_risk"]
                ],
                int(block.partial_ic.gt(0).sum()),
                int(block.partial_risk.lt(0).sum()),
            ]
        )
    return table(
        [
            "月",
            "年数",
            "批次",
            "边际与收益",
            "同行调整后",
            "低 PB 与收益†",
            "边际与低 PB†",
            "收益偏相关",
            "风险偏相关",
            "收益正向次数",
            "风险负向次数",
        ],
        rows,
    )


def rights_table(t):
    rows = []
    for r in t["subscriptions"].itertuples():
        main = scope(t, r.years, r.rule)
        rows.append(
            [
                r.years,
                r.rule,
                r.affected,
                pct(main.annual),
                pct(r.annual),
                pct(r.loss),
                pct(main.persistent),
                pct(r.persistent),
            ]
        )
    return table(
        ["年数", "范围", "涉及持仓", "主年化", "放弃后年化", "放弃后亏损率", "主持续风险", "放弃后持续风险"],
        rows,
    )


def robustness(t):
    rows = []
    f = t["comparisons"]
    for row in f[(f.rule == "至少30%") & (f.against == "常态全体")].itertuples(index=False):
        rows.append(
            [
                row.month,
                row.years,
                row.cohorts,
                row.n,
                pp(row.delta),
                pp(row.fee_delta),
                pp(row.quote_delta),
                pp(row.other_delta),
                pp(row.mark_delta),
                pp(row.loss_delta),
                pp(row.risk_delta),
            ]
        )
    return table(
        [
            "月",
            "年数",
            "批次",
            "笔数",
            "年化差",
            "每侧10bp",
            "主复权链",
            "另一复权链",
            "保留末价",
            "亏损率差",
            "持续风险差",
        ],
        rows,
    )


def windows(t):
    rows = []
    for r in t["windows"].itertuples(index=False):
        if r.rule not in ["常态全体", "至少30%", "低PB等量"] or r.period == "全期":
            continue
        rows.append(
            [
                r.years,
                r.period,
                r.rule,
                r.entries,
                r.invested,
                int(r.n),
                pct(r.annual),
                pp(r.diff),
                pct(r.loss, 1),
                pct(r.risk, 1),
            ]
        )
    return table(
        ["年数", "区间", "规则", "入场年", "持仓期数", "笔数", "年化", "较常态差", "亏损", "持续风险"], rows
    )


def risk_table(t):
    rows = []
    for h in (3, 5):
        for rule in ("全池", "常态全体", *[cutoff_name(c) for c in CUTS]):
            r = scope(t, h, rule)
            rows.append(
                [
                    h,
                    rule,
                    pct(r.loss),
                    pct(r.loss20),
                    pct(r.loss30),
                    pct(r.loss50),
                    pct(r.persist20),
                    pct(r.persistent),
                    pct(r.persist50),
                    pct(r.persist24),
                    pct(r.dd50),
                ]
            )
    return table(
        [
            "年数",
            "范围",
            "期末亏损",
            "损失≥20%",
            "≥30%",
            "≥50%",
            "持续20%",
            "持续30%",
            "持续50%",
            "持续24月且损失≥30%",
            "回撤≥50%",
        ],
        rows,
    )


def repairs(t):
    rows = []
    for r in t["repair"].itertuples():
        rows.append(
            [
                r.years,
                r.rule,
                r.kind,
                r.months,
                r.n,
                r.unknown,
                r.complete,
                r.incomplete,
                r.repaired,
                r.unresolved,
                pct(r.fraction, 1),
            ]
        )
    return table(
        [
            "年数",
            "范围",
            "期末类别",
            "再看月数",
            "期末笔数",
            "权利未定",
            "可比笔数",
            "未完整观察",
            "已回本",
            "仍未回本",
            "修复比例",
        ],
        rows,
    )


def transition_table(t):
    return table(
        [
            "入场范围",
            "第三年状态",
            "相同持仓",
            "五年不亏",
            "五年亏损",
            "五年严重持续",
            "途中回本后又亏",
            "五年回收未定",
        ],
        [
            [r.rule, r.kind, r.n, r.gained, r.loss, r.severe, r.temporary, r.rights]
            for r in t["transition"].itertuples()
        ],
    )


def counts(t):
    rows = []
    for r in t["positions"].itertuples():
        rows.append(
            [
                r.years,
                r.rule,
                r.n,
                r.issuers,
                r.bank,
                r.losses,
                r.persistent,
                r.unknown,
                r.swaps,
                r.stale,
                r.limit,
                r.large_drawdown,
                pct(r.worst, 1),
            ]
        )
    return table(
        [
            "年数",
            "范围",
            "笔数",
            "公司",
            "银行笔数",
            "亏损",
            "严重持续",
            "回收未定",
            "换股",
            "末日停牌",
            "末日跌停",
            "回撤过半",
            "最差一笔累计",
        ],
        rows,
    )


def draw_table(t):
    return table(
        ["年数", "指标", "批次", "实测", "同业随机中位", "中间 95%", "实测更优比例", "持平比例"],
        [
            [
                r.years,
                r.metric,
                r.cohorts,
                pct(r.observed),
                pct(r.median),
                f"{pct(r.low)} 至 {pct(r.high)}",
                pct(r.win, 1),
                pct(r.tie, 1),
            ]
            for r in t["randomized"].itertuples()
        ],
    )


def summary_coverage(t):
    signals = t["signals"]
    out = []
    for r in t["market_counts"].sort_values("signal").itertuples():
        day = r.signal
        part = signals[signals.signal.eq(day)]
        out.append(
            [
                str(day.date()),
                int(r.traded),
                int(r.big),
                int(r.big_suspended),
                int(r.blocked),
                int(r.n),
                int(part.status.eq("常态").sum()),
                int(part.status.eq("修复").sum()),
                int(part.margin.isna().sum()),
                int(r.threshold_conflict),
                int(r.no_route),
            ]
        )
    return table(
        [
            "信号日",
            "沪深交易",
            "交易中过线",
            "另停牌过线",
            "建仓受限",
            "可买入",
            "常态",
            "修复",
            "暂缓",
            "市值分歧",
            "缺行业",
        ],
        out,
    )


def exits(t):
    rows = []
    v = t["outcomes"]
    v = v[v.signal.dt.year >= 2015]
    for group, mode in [(SWAPS, "换股"), (OPTIONS, "行权假设"), (UNCERTAIN, "转退市板块")]:
        for code, e in group.items():
            chosen = v[v.code.eq(code)]
            affected = chosen[chosen.exit >= e.date]
            useful = affected.loc[affected.month.eq(9)]
            rows.append(
                [
                    f"[{e.name}]({e.source})",
                    code,
                    mode,
                    e.date,
                    e.instrument,
                    e.ratio or "待定",
                    len(affected),
                    len(useful),
                    len(useful[useful.margin.ge(0.3) & useful.status.eq("常态")]),
                    int(useful.otc.notna().sum()),
                ]
            )
    return table(
        [
            "证据",
            "原代码",
            "处理",
            "事件日",
            "去向",
            "比例或元",
            "涉及所有月份",
            "涉及9月",
            "9月30%组",
            "有近期转让报价",
        ],
        rows,
    )


def impacts(t):
    rows = []
    for h in (3, 5):
        for rule in ("全池", "常态全体", "至少30%"):
            r = scope(t, h, rule)
            rows.append(
                [
                    h,
                    rule,
                    pct(r.annual),
                    pct(r.last_mark),
                    pct(r.otc),
                    pct(r.quoted),
                    pct(r.other),
                    pct(r.net10bp),
                    pct(r.observed_risk),
                    pct(r.possible_risk),
                ]
            )
    return table(
        [
            "年数",
            "规则",
            "零回收压力",
            "保留末价",
            "近期转让报价",
            "主复权",
            "另一复权",
            "每侧10bp",
            "不计未定的持续风险",
            "未定全部受损",
        ],
        rows,
    )


def appendix(t):
    s = t["signals"].query("signal.dt.year>=2015", engine="python")
    dates = table(
        ["观察日", "利率日", "东财十年", "中债十年", "误差 bp"],
        [
            [str(r.signal.date()), str(r.day.date()), pct(r.rate, 4), pct(r.official, 4), num(r.diff_bp, 4)]
            for r in t["rates"].itertuples()
        ],
    )
    policy = table(
        [
            "行业参数组",
            "额外溢价",
            "近期比重",
            "利润留存上限",
            "稳态延续",
            "数量弹性",
            "成本暴露",
            "售价暴露",
        ],
        [
            [
                k,
                pct(r.premium),
                pct(r.latest),
                pct(r.retention),
                pct(r.persistence),
                r.demand,
                r.input,
                r.output,
            ]
            for k, r in STYLES.items()
        ],
    )
    mapping = table(
        ["历史一级行业", "组别", "需求", "上游", "出厂价格"],
        [[k, r.model, r.downstream or "—", r.upstream or "—", r.output or "—"] for k, r in ROUTES.items()],
    )
    bj = table(
        ["观察日", "北交所截面家数", "最大市值原代码", "对应新代码", "收盘", "总市值亿元"],
        [
            [str(r.signal.date()), r.n, r.old, r.ticker, num(r.price), num(r.cap)]
            for r in t["beijing"].itertuples()
        ],
    )
    sources = table(
        ["除息日", "普通股代码及公告", "每股分红"],
        [[d, f"[{code}]({url})", num(cash, 6)] for (code, d), (cash, url) in AWARDS.items()],
    )
    combined = table(
        ["除息日", "证券及公告", "平台部分金额", "每股含税合计"],
        [
            [d, f"[{code}]({url})", num(partial, 5), num(total, 5)]
            for (code, d), (partial, total, url) in COMBINED.items()
        ],
    )
    odd = table(
        ["日期", "证券及公告", "股东每股现金", "股东每股新增股数", "权息参考处理"],
        [
            [d, f"[{code}]({url})", a, b, f"现金 {c} 元，股数变化 {e}"]
            for (code, d), (a, b, c, e, url) in DIFFERENTIAL.items()
        ]
        + [
            [d, f"[{code}]({url})", 0, 0, f"重整转增 {n} 股不分给原股东"]
            for (code, d), (n, url) in NO_DISTRIBUTION.items()
        ],
    )
    dropped = table(
        ["状态或首要原因", "证券与入场日组合数"], [[k, n] for k, n in s.reason.value_counts().items()]
    )
    tail = table(
        ["年数", "范围", "类别", "笔数", "曾修复", "已修复中位日数", "回收未定", "其余未回本"],
        [
            [r.years, r.rule, r.kind, r.n, r.recovered, num(r.median_days, 0), r.unknown, r.censored]
            for r in t["tail"].itertuples()
        ],
    )
    extended = table(
        ["年数", "入场年", "规则", "持仓笔数", "年化", "亏损", "持续风险"],
        [
            [r.years, r.year, r.rule, int(r.n), pct(r.annual), pct(r.loss), pct(r.persistent)]
            for r in t["earlier"].itertuples()
            if r.year < 2015
        ],
    )
    liquidity = table(
        [
            "年数",
            "范围",
            "受限笔数",
            "能跟踪退出",
            "仍未退出",
            "平均延期天数",
            "计划日累计",
            "首个可售日累计",
        ],
        [
            [r.years, r.rule, r.n, r.sold, r.unresolved, num(r.wait_days, 1), pct(r.scheduled), pct(r.actual)]
            for r in t["liquidity"].itertuples()
        ],
    )
    return f"""# Lab 07 · 完整检验表

[研究结论](4-研究结论.md) · [口径与来源](1-数据来源与口径.md) · [交互试算](6-安全边际实验台.html)

数据截止 2026-09-24。除扩展试验外，9 月入场的 3 年组覆盖 2015–2023 年，5 年组覆盖 2015–2021 年。所有“差”均以百分点记录。风险差为入选组减基准，负值表示入选组风险较低。未核实清偿的退市权益按零回收压力处理，另列敏感性。

## 1　逐日资格审计

{summary_coverage(t)}

“交易中过线”与“另停牌过线”分列。市值分歧是只按已公告有效股本计算的门槛结论与日市值不同的数量。最终选择方法见[数据口径](1-数据来源与口径.md)。此表含另做的 2013、2014 年 9 月对照。

{bj}

{dropped}

原因按首次未通过的条件互斥计数，同一公司可出现在多个批次。本表只数主期和两组换月试验，每个信号只计一次，不按 3 年与 5 年重复计算。

## 2　安全边际累积门槛

{thresholds(t)}

累计与年化分别按有仓入场年取均值。含空仓年化额外将无股票的年份按零计。全池含无法给价的股票，常态全体为主要参照。

## 3　互斥档位

{bands(t)}

每笔只进一个档。样本少的年份仍等权，因此不能将小样本档位最高的年化当作最优参数。

## 4　逐年持有与指数

{by_year(t)}

“300 全收益”和“全指全收益”均取官方全收益点位。周期内不做年度重选，下一年另开一个独立批次。

## 5　成对检验和控制项

{comparisons(t)}

“同行等量低 PB”每年在入选的各行业内按市净率从低到高买入与模型相同家数，允许重合。胜、平和总批次按同年比较，年化差绝对值不超过 10⁻¹² 记为平局。

{ranks(t)}

各期对常态公司的安全边际、低市净率、含息财富与严重持续亏损标志分别排名，低市净率越便宜秩越高。† 表示减去该期一级行业内的平均秩。最后两种偏相关先做相同的行业调整，再从信号和结果各自剔除低 PB 秩的线性部分，计算剩余量之间的相关系数。对各入场年等权平均。正收益相关和负风险相关对模型有利。这里只比较排序，不能证明因果关系或可实现的策略超额。

除原始 30% 规则外，估值参数扰动均重新估值、再按相同门槛入选。双源严检要求期末权益可核验、滚动三期扣非均有两源一致值、至少三份年报的扣非和加权 ROE 能以两源印证。分红严检要求路径没有分配、价格或因子冲突提示。后者及剔除退出未定是事后数据诊断，不能当作入场前可用的交易条件。

{draw_table(t)}

按每期每个行业原有入选家数不放回抽取 4,000 组。中间 95% 是模拟对照的分布范围，不是未来收益区间。胜率不含持平抽样，亏损类指标越低越好。

## 6　时点、费用和跨窗口

{robustness(t)}

{windows(t)}

共同年份统一 2015–2021 年。非重叠对照从 2015 年起，间隔与持有年数相同。此表将空仓按零收益现金处理。

{extended}

早期两年可比年报较少。这里只给关闭短期外部变化的独立对照，不混入主要检验。

## 7　亏损口径

{risk_table(t)}

{impact_table(t)}

亏损本金占比只把低于初始本金的缺口相加，除以该批次全部起始本金，再按有仓批次等权平均。严重持续列只累加符合严重持续标准的头寸。盈利不抵销这些缺口，因此这两列既非组合总回报，也非永久损失估计。

期末损失只看终点。持续 20%、30%、50% 均额外要求最近 12 个月的每个观察值低于本金。回撤从窗口内运行峰值起算，所以回撤过半仍可能以盈利结束。

{counts(t)}

上表只列持仓次数，未除以总笔数。每个发行人在不同入场年被视为不同持有窗口。同一家公司的多次观察及相邻年份的持有期并不相互独立。

## 8　到期后有没有修复？

{repairs(t)}

“回收未定”包含在未完整观察之内，不再相加。已完整观察且仍未回本也不保证未来不会回本。

{tail}

这张表延伸到资料截止日，各批次可跟踪时长不同。中位日数只对确实已修复的持仓计算，不能解释为全部亏损头寸的预期等待时间。

### 同一笔投资从三年到五年

{transition_table(t)}

匹配同一股票和入场日。第三年严重持续是第三年亏损的子集，不重复加总。“途中回本后又亏”只针对第三年亏损的持仓，指其后曾在可售日回到本金、第五年末又跌回本金以下。五年回收未定包含在零回收压力情景的亏损计数中。

## 9　退市、换股与回收假设

{exits(t)}

事件日为可流通日、选择权申报截止日或摘牌日。涉及笔数按公司、入场日和持有期限计算。于到期日之后发生的退出不算成到期回收损失。进入退市板块的未决权益假定旧股一比一确权，转让报价须在到期前 31 个自然日内有实际成交，否则继续按零回收压力处理。转让价为单源参考，并无流动性保证。

{impacts(t)}

{rights_table(t)}

放弃配股时不追加本金，也不计认购权的复权收益。只剔除已核实的配股调整，不去掉一般分红和送股。其余条件保持一致。

{liquidity}

延期表只看 9 月入场且到期停牌或跌停的持仓。最后两列对其后首次可售的同一组持仓比较平均累计回报。等待天数为自然日，不把首次可售日假装成原期限，也没有在退市板块模拟强制成交。

“保留末价”只保留最后一笔 A 股可见报价，不代表回收上限。“不计未定”与“未定全部受损”均保留原始分母，分别将所有未定头寸视为未达、已达严重持续亏损门槛。这里只度量已观察到的持续亏损与信息不全的影响，不估计法律意义上的永久损失概率。

## 10　原始证据与假设

{sources}

以上是现金分配来源发生冲突、可以由公告判明公众股东档次或多期合计金额的事件。复算还要求与除权参考价匹配。

{combined}

上表单独列出两路同时低列的分配，包含特别股息等项目。实际入账使用公告中的含税合计，普通股息只计一次。核验范围覆盖全期原始记录，部分公告不在任何实际持仓期内。

{odd}

{dates}

{policy}

年化股权成本为当时十年期国债收益率加 {pct(ERP)} 再加行业额外溢价，借款压力高时另加 0.5 个百分点。基准参数未按后续涨跌调整。

{mapping}

[时间边界与原始文档](1-数据来源与口径.md) · [返回 Lab](README.md)
"""
