"""生成可由持仓复算的中文检验表。"""

from __future__ import annotations

import pandas as pd
from book08 import LABEL
from property08 import NAMES
from risk08 import DIM

ORDER = [(20, 3), (30, 3), (20, 5), (30, 5)]


def pct(v, d=2):
    return "—" if pd.isna(v) else f"{v:.{d}%}"


def pp(v):
    if pd.isna(v):
        return "—"
    if abs(v) < 1e-12:
        return "0.00"
    return f"{v * 100:+.3f}" if abs(v) < 0.00005 else f"{v * 100:+.2f}"


def number(v, d=2):
    return "—" if pd.isna(v) else f"{v:.{d}f}"


def table(headers, rows):
    def render(items):
        if len(headers) != len(items):
            raise ValueError("表格列未对齐")
        return "| " + " | ".join(str(v).replace("|", "∣").replace("\n", " ") for v in items) + " |"

    return "\n".join([render(headers), render(["---"] * len(headers)), *(render(line) for line in rows)])


def pick(t, c, h, k="keep", month=9):
    return t["summary"].set_index(["month", "cut", "years", "rule"]).loc[(month, c, h, k)]


def summary(t, strategies):
    rows = []
    for c, h in ORDER:
        for k in strategies:
            if c == 30 and k.startswith("subset"):
                continue
            r = pick(t, c, h, k)
            rows.append(
                [
                    f"{c}%",
                    h,
                    LABEL[k],
                    int(r.positions),
                    f"{int(r.invested)}/{int(r.cohorts)}",
                    pct(r.total),
                    pct(r.annual),
                    pct(r.loss),
                    pct(r.risk),
                    int(r.cases),
                    pct(r.loss_amount),
                    pct(r.bank_share, 1),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "组合",
            "持仓",
            "有仓/总年数",
            "累计",
            "年化",
            "期末亏损",
            "严重持续",
            "重亏笔数",
            "本金缺口",
            "银行权重",
        ],
        rows,
    )


def highlights(t):
    rows = []
    for c, h in ORDER:
        o, r, p, s = [pick(t, c, h, k) for k in ["base", "keep", "pb", "pb_clean"]]
        arrow = lambda a, b: f"{a} → {b}"
        rows.append(
            [
                f"{c}%",
                h,
                arrow(int(o.positions), int(r.positions)),
                arrow(int(o.cases), int(r.cases)),
                arrow(pct(o.risk), pct(r.risk)),
                arrow(pct(o.annual), pct(r.annual)),
                pct(p.risk),
                pct(s.risk),
            ]
        )
    return table(
        [
            "门槛",
            "持有年数",
            "持仓笔数",
            "重亏笔数",
            "重亏率",
            "含息年化",
            "同行低 PB 重亏率",
            "同筛低 PB 重亏率",
        ],
        rows,
    )


def company_hit(t, full=False):
    rows = []
    for r in t["hit"].query("month==9").itertuples():
        if not full and r.method != "keep":
            continue
        rows.append(
            [
                str(r.cut) + "%",
                r.years,
                DIM.get(r.method, "两项及以上"),
                r.total,
                r.n,
                r.cases,
                r.caught,
                r.missed,
                pct(r.recall, 1),
                pct(r.precision, 1),
                r.up,
                r.doubled,
            ]
        )
    return table(
        [
            "门槛",
            "年数",
            "警报",
            "候选",
            "触发",
            "重亏",
            "命中",
            "漏判",
            "识别比例",
            "命中/触发",
            "触发后盈利",
            "终值≥2倍",
        ],
        rows,
    )


def denominators(t):
    rows = []
    for c, h in ORDER:
        for k in ["base", "keep", "pb", "pb_clean"]:
            s = pick(t, c, h, k)
            g = t["positions"]
            a = g[(g.signal.dt.month == 9) & g[k] & (g.cut == c) & (g.years == h)]
            rows.append(
                [
                    f"{c}%",
                    h,
                    LABEL[k],
                    len(a),
                    a.code.nunique(),
                    int(a.model.eq("银行").sum()),
                    a.loss.sum(),
                    a.risk.sum(),
                    a.loc[a.risk, "code"].nunique(),
                    pct(a.risk.mean()),
                    pct(s.risk),
                    pct(a.drawdown.min()),
                    a.unknown.sum(),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "组合",
            "笔数",
            "公司",
            "银行笔数",
            "期末亏损",
            "重亏",
            "重亏公司",
            "按笔重亏率",
            "按年重亏率",
            "最深回撤",
            "回收未定",
        ],
        rows,
    )


def yearly(t):
    q = t["batches"].query("month==9").set_index(["cut", "years", "year", "rule"])
    rows = []
    for c, h in ORDER:
        for yr in range(2015, 2027 - h):
            a, b, p, s = [q.loc[(c, h, yr, k)] for k in ["base", "keep", "pb", "pb_clean"]]
            rows.append(
                [
                    f"{c}%",
                    h,
                    yr,
                    f"{int(a.n)} → {int(b.n)}",
                    f"{int(a.count_risk)} → {int(b.count_risk)}",
                    pct(a.annual),
                    pct(b.annual),
                    pct(p.annual),
                    pct(s.annual),
                    pct(b.risk),
                    pct(p.risk),
                    int(p.overlap),
                    int(s.overlap),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "建仓年",
            "持仓",
            "重亏",
            "原年化",
            "筛后年化",
            "低 PB",
            "同筛低 PB",
            "筛后重亏率",
            "低 PB 重亏率",
            "低 PB 重合",
            "同筛重合",
        ],
        rows,
    )


def months(t):
    rows = []
    for c, h in ORDER:
        for m in [5, 9, 11]:
            a, b, p = [pick(t, c, h, k, m) for k in ["base", "keep", "pb"]]
            active = t["batches"]
            active = active[
                (active.cut == c) & (active.years == h) & (active.month == m) & (active.rule == "keep")
            ]
            rows.append(
                [
                    f"{c}%",
                    h,
                    m,
                    int(a.cohorts),
                    int(b.positions),
                    int(b.invested),
                    pct(a.risk),
                    pct(b.risk),
                    pct(p.risk),
                    pp(b.risk - a.risk),
                    pp(b.annual - a.annual),
                    pct(active.risk[active.n > 0].mean()),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "入场月",
            "批次",
            "筛后持仓",
            "有仓年数",
            "原重亏率",
            "筛后",
            "低 PB",
            "重亏率差",
            "年化差",
            "只算有仓重亏率",
        ],
        rows,
    )


def severity(t):
    rows = []
    for c, h in ORDER:
        for k in ["base", "keep", "pb", "pb_clean"]:
            r = pick(t, c, h, k)
            rows.append(
                [
                    f"{c}%",
                    h,
                    LABEL[k],
                    pct(r.risk20),
                    pct(r.risk),
                    pct(r.risk50),
                    pct(r.risk24),
                    pct(r.dd50),
                    pct(r.severe_amount),
                    pct(r.right_risk),
                    pct(r.risk_min),
                    pct(r.risk_max),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "组合",
            "持续损失≥20%",
            "≥30%",
            "≥50%",
            "持续24月≥30%",
            "回撤过半",
            "重亏缺口",
            "放弃配股的重亏率",
            "已确认路径",
            "含未决压力",
        ],
        rows,
    )


def stress(t):
    rows = []
    for c, h in ORDER:
        for k in ["base", "keep", "pb", "pb_clean"]:
            s = pick(t, c, h, k)
            rows.append(
                [
                    f"{c}%",
                    h,
                    LABEL[k],
                    pct(s.annual),
                    pct(s.net),
                    pct(s.without_rights),
                    pct(s.quoted_annual),
                    pct(s.alt_annual),
                    pct(s.otc_annual),
                    pct(s.last_annual),
                    pct(s.price_gap),
                    pct(s.slower),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "组合",
            "年化",
            "单边10 bp",
            "不参与配股",
            "原复权链",
            "复核链",
            "转让报价",
            "保留末价",
            "路径有提示",
            "跑输沪深300全收益",
        ],
        rows,
    )


def followup(t, brief=False):
    rows = []
    for r in t["tracking"].itertuples():
        if brief and (r.rule not in ["base", "keep"] or r.kind != "risk" or r.months != 24):
            continue
        rows.append(
            [
                f"{r.cut}%",
                r.years,
                LABEL[r.rule],
                "重亏" if r.kind == "risk" else "亏损",
                r.months,
                r.cases,
                r.complete,
                r.short,
                r.recovered,
                r.unrecovered,
                pct(r.rate, 1),
                r.ever,
                r.censored,
            ]
        )
    return table(
        [
            "门槛",
            "年数",
            "策略",
            "到期类别",
            "再看月数",
            "总笔数",
            "可跟满",
            "不完整",
            "期内回本",
            "仍未回本",
            "回本率",
            "至截止曾回本",
            "截止仍未回本",
        ],
        rows,
    )


def cases(t, both=True):
    q = t["positions"].query("base and cut==20 and risk")
    q = q[q.signal.dt.month == 9]
    if not both:
        q = q[q.margin.ge(0.30)]
    rows = []
    for r in q.sort_values(["years", "signal", "code"]).itertuples():
        rows.append(
            [
                r.signal.year,
                r.prior_label,
                r.code,
                r.years,
                pct(r.margin),
                r.score,
                "漏判" if r.keep else "命中",
                pct(r.terminal - 1),
                pct(r.drawdown),
                str(r.recovery.date()) if pd.notna(r.recovery) else "未见",
                r.why or "无",
            ]
        )
    return table(
        [
            "入场年",
            "简称",
            "证券",
            "年数",
            "安全边际",
            "项数",
            "判定",
            "累计含息",
            "最大回撤",
            "期后首个回本日",
            "警报线索",
        ],
        rows,
    )


def simulations(t):
    rows = []
    for r in t["simulation"].itertuples():
        name = {"risk": "重亏率", "annual": "年化", "loss": "期末亏损", "loss_amount": "本金缺口"}[r.metric]
        rows.append(
            [
                f"{r.cut}%",
                r.years,
                "行业及数量" if r.mode == "sector" else "只匹配数量",
                name,
                pct(r.real),
                pct(r.p025),
                pct(r.median),
                pct(r.p975),
                pct(r.beat, 1),
                pct(r.tie, 1),
            ]
        )
    return table(
        ["门槛", "年数", "匹配项", "指标", "实测", "2.5%分位", "随机中位", "97.5%分位", "实测更优", "持平"],
        rows,
    )


def comparison(t):
    rows = []
    for c, h in ORDER:
        b = pick(t, c, h)
        for k in ["base", "pb_before", "pb", "pb_clean", "pb_trim"]:
            a = pick(t, c, h, k)
            rows.append(
                [
                    f"{c}%",
                    h,
                    LABEL[k],
                    int(a.positions),
                    int(a.overlap),
                    pct(a.annual),
                    pp(b.annual - a.annual),
                    pct(a.risk),
                    pp(b.risk - a.risk),
                    pct(a.loss),
                    pct(a.loss_amount),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "对照",
            "持仓",
            "与筛后重合",
            "对照年化",
            "年化差",
            "对照重亏率",
            "重亏率差",
            "亏损率",
            "本金缺口",
        ],
        rows,
    )


def shifts(t):
    rows = []
    for c, h in ORDER:
        a = t["attribution"].query("cut==@c and years==@h").set_index("metric")
        r = a.loc["risk"]
        y = a.loc["annual"]
        rows.append(
            [f"{c}%", h, pp(r.gap), pp(r.sector), pp(r.within), pp(y.gap), pp(y.sector), pp(y.within)]
        )
    return table(
        ["门槛", "年数", "重亏率差", "行业配置", "同行选择", "年化差", "行业配置", "同行选择"], rows
    )


def time_windows(t):
    rows = []
    for r in t["window"].query("ref=='base'").itertuples():
        rows.append(
            [
                f"{r.cut}%",
                r.years,
                r.window,
                r.periods,
                int(r.n),
                pct(r.annual),
                pp(r.annual_gap),
                pct(r.risk),
                pp(r.risk_gap),
                f"{r.improved}/{r.worse}/{r.cohorts}",
                pp(r.amount_gap),
            ]
        )
    return table(
        [
            "门槛",
            "年数",
            "范围",
            "入场年",
            "笔数",
            "年化",
            "年化差",
            "重亏率",
            "重亏率差",
            "下降/上升/总期",
            "本金缺口差",
        ],
        rows,
    )


def influence(t):
    rows = []
    for c, h in ORDER:
        f = t["issuer"].query("cut==@c and years==@h")
        d = t["window"].query("ref=='base' and cut==@c and years==@h and window=='全部'").iloc[0]
        low = f.loc[f.risk_gap.idxmin()]
        high = f.loc[f.risk_gap.idxmax()]
        rows.append(
            [
                f"{c}%",
                h,
                len(f),
                pp(d.min_risk_gap),
                pp(d.max_risk_gap),
                pp(low.risk_gap),
                pp(high.risk_gap),
                pp(f.annual_gap.min()),
                pp(f.annual_gap.max()),
                int(f.empty_years.max()),
            ]
        )
    return table(
        [
            "门槛",
            "年数",
            "公司数",
            "去一年最小重亏差",
            "去一年最大",
            "去一家最小",
            "去一家最大",
            "年化差最小",
            "年化差最大",
            "最多空仓年",
        ],
        rows,
    )


def cash_split(t):
    f = t["cash"].groupby(["cut", "years"]).mean(numeric_only=True)
    rows = []
    for c, h in ORDER:
        r = f.loc[(c, h)]
        rows.append(
            [
                f"{c}%",
                h,
                pct(r.cash),
                number(r.avoided * 100),
                number(r.missed * 100),
                number(r.net * 100),
                pct(pick(t, c, h, "cash").annual),
                pct(pick(t, c, h, "keep").annual),
            ]
        )
    return table(
        ["门槛", "年数", "现金占比", "少亏元", "错过盈利元", "留现金净差元", "留现金年化", "再分配年化"],
        rows,
    )


def peer_sensitivity(t):
    rows = []
    for h in [3, 5]:
        q = t["property"].query("cut==20 and years==@h")
        for r in q.itertuples():
            rows.append(
                [
                    h,
                    NAMES[r.test],
                    r.n,
                    r.events,
                    pct(r.annual),
                    pct(r.risk),
                    r.pb_events,
                    pct(r.pb_annual),
                    pct(r.pb_risk),
                ]
            )
    return table(
        [
            "年数",
            "附加条件",
            "笔数",
            "重亏",
            "年化",
            "重亏率",
            "匹配低 PB 重亏",
            "低 PB 年化",
            "低 PB 重亏率",
        ],
        rows,
    )


def yearly_sources(t):
    rows = []
    for r in t["credit"].itertuples():
        if r.signal.month != 9:
            continue
        rows.append(
            [
                f"[{r.month_key}]({r.url})",
                str(r.released.date()),
                f"{r.credit:.1f}%",
                f"{r.inventory:.1f}%",
                *["是" if k else "否" for k in [r.flag, r.two, r.three, r.mean_flag]],
            ]
        )
    return table(
        [
            "同期原表",
            "发布日期",
            "国内贷款同比",
            "待售面积同比",
            "单期",
            "连续两期",
            "连续三期",
            "三期均值",
        ],
        rows,
    )


def factor_table(t):
    rows = []
    for c, h in ORDER:
        full = pick(t, c, h)
        for k in DIM:
            only = pick(t, c, h, "only_" + k)
            omit = pick(t, c, h, "except_" + k)
            rows.append(
                [
                    f"{c}%",
                    h,
                    DIM[k],
                    int(only.positions),
                    pct(only.risk),
                    pct(only.annual),
                    int(omit.positions),
                    pct(omit.risk),
                    pct(omit.annual),
                    pp(omit.risk - full.risk),
                    pp(omit.annual - full.annual),
                ]
            )
    return table(
        [
            "门槛",
            "年数",
            "指标",
            "单项留仓",
            "单项重亏率",
            "单项年化",
            "取消后留仓",
            "取消后重亏率",
            "取消后年化",
            "重亏差",
            "年化差",
        ],
        rows,
    )


def ladder(t):
    rows = []
    for r in t["bridge"].itertuples():
        if r.rule not in ["base", "keep", "pb", "pb_clean"]:
            continue
        rows.append(
            [
                f"{r.cut}%",
                LABEL[r.rule],
                {"all": "全部", "risk": "重亏", "loss": "亏损"}[r.kind],
                r.n,
                r.healed,
                r.loss5,
                r.risk5,
                r.deepened,
                r.return_then_lost,
            ]
        )
    return table(
        [
            "门槛",
            "组合",
            "第三年状态",
            "笔数",
            "五年回本",
            "五年亏损",
            "五年重亏",
            "转为重亏",
            "途中回本又亏",
        ],
        rows,
    )


def post_all(t):
    rows = [
        [r.years, r.section, r.n, r.companies, r.events, r.industry, r.warnings, r.identified, r.up]
        for r in t["developers"].itertuples()
    ]
    return table(
        ["年数", "入场段", "持仓", "公司", "重亏", "只看行业触发", "叠加负担后", "命中重亏", "触发后盈利"],
        rows,
    )


def patterns(t):
    rows = [
        [
            f"{r.cut}%",
            r.years,
            r.pattern,
            r.n,
            r.firms,
            r.removed,
            r.losses,
            r.severe,
            r.winners,
            pct(r.mean),
        ]
        for r in t["patterns"].itertuples()
    ]
    return table(
        ["门槛", "年数", "组合", "笔数", "公司", "剔除", "期末亏损", "重亏", "盈利", "逐笔平均累计"], rows
    )
