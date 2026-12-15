"""阅读报告按实际统计表生成。关键数字来自公开的离线复算。"""

from __future__ import annotations

import pandas as pd
from evidence07 import (
    against,
    batch_panel,
    by_year,
    comparisons,
    draw_table,
    num,
    pct,
    positions,
    pp,
    scope,
    table,
    thresholds,
    transition_table,
)
from outcomes07 import CUTS, cutoff_name


def key_result(t, h):
    selected = scope(t, h, "至少30%")
    base = scope(t, h, "常态全体")
    pair = against(t, h)
    audit = positions(t, h, "至少30%")
    return (
        f"**持有 {h} 年。** 30% 组共有 {int(selected.n)} 笔，来自 {int(audit.issuers)} 家公司。"
        f"入选批次的平均累计含息收益为 {pct(selected.total)}，平均年化为 {pct(selected.annual)}，常态全体年化为 {pct(base.annual)}。"
        f"在 {int(pair.cohorts)} 个可比年份中跑赢 {int(pair.wins)} 次。"
        f"期末亏损率为 {pct(selected.loss)}，严重持续亏损率为 {pct(selected.persistent)}，"
        f"同年常态全体对应的两项分别为 {pct(pair.ref_loss)} 和 {pct(pair.ref_risk)}。"
    )


def judgement(t):
    pairs = [against(t, h) for h in (3, 5)]
    matched = [against(t, h, ref="同行配权") for h in (3, 5)]
    pb = [against(t, h, ref="低PB等量") for h in (3, 5)]
    xbank = [against(t, h, "除银行30%", "除银行") for h in (3, 5)]
    if all(p.delta > 0 and p.risk_delta < 0 for p in pairs):
        msg = "9 月入场时，安全边际至少 30% 的公司比常态全体回报更高，严重持续亏损更少。"
    elif all(p.risk_delta < 0 for p in pairs):
        msg = "30% 组在两种期限均降低了严重持续亏损率，收益优势则取决于持有期限。"
    elif all(p.delta > 0 for p in pairs):
        msg = "30% 组在两种期限的历史年化收益都更高，持续亏损风险的改善不一致。"
    else:
        msg = "30% 规则未能在两种持有期限同时稳定改善收益和严重持续亏损率。"
    if not all(r.delta > 0 for r in matched + pb + xbank):
        msg += "固定行业和持股数后，直接选低市净率股票就能得到十分接近的结果。"
    else:
        msg += "同行、低市净率和剔除银行三项对照的样本平均年化差均为正，独立入场周期仍然有限。"
    return msg


def stress(t):
    rows = []
    for h in (3, 5):
        for rule in ["全池", "常态全体", "至少30%"]:
            p = positions(t, h, rule)
            r = scope(t, h, rule)
            rows.append(
                [
                    h,
                    rule,
                    int(p.n),
                    int(p.persistent),
                    int(p.unknown),
                    pct(r.annual),
                    pct(r.otc),
                    pct(r.last_mark),
                    f"{pct(r.observed_risk)} 至 {pct(r.possible_risk)}",
                ]
            )
    return table(
        [
            "年数",
            "范围",
            "笔数",
            "严重持续笔数",
            "回收未定笔数",
            "零回收年化",
            "转让报价年化",
            "末价年化",
            "持续风险情景范围",
        ],
        rows,
    )


def matching_windows(t):
    rows = []
    for h in (3, 5):
        for period in ["共同年份", "互不重叠"]:
            f = t["windows"]
            r = f[(f.years == h) & (f.period == period) & (f.rule == "至少30%")].iloc[0]
            rows.append(
                [
                    h,
                    period,
                    r.entries,
                    int(r.invested),
                    pct(r.annual),
                    pp(r["diff"]),
                    pct(r.loss),
                    pct(r.risk),
                ]
            )
    return table(
        ["年数", "窗口", "入场年份", "有仓批次", "年化", "对常态年化差", "期末亏损率", "严重持续率"], rows
    )


def repair_panel(t):
    r = t["repair"].query("rule in ('常态全体','至少30%') and kind=='亏损'")
    return table(
        ["持有年数", "规则", "后看月数", "亏损笔数", "可完整观察", "已回本", "仍未回本", "回本比例"],
        [
            [x.years, x.rule, x.months, x.n, x.complete, x.repaired, x.unresolved, pct(x.fraction, 1)]
            for x in r.itertuples()
        ],
    )


def findings(t, lock):
    o = t["outcomes"]
    s = o[(o.signal.dt.year >= 2015) & (o.month == 9)]
    info = t["market_counts"]
    sept = info[(info.signal.dt.year >= 2015) & info.signal.dt.month.eq(9)]
    p3, p5 = [positions(t, h, "至少30%") for h in (3, 5)]
    annual = t["thresholds"].query("month==9")
    main = annual[annual.rule.isin([cutoff_name(x) for x in CUTS])]
    curve = []
    for h in (3, 5):
        rates = main[main.years == h].set_index("rule").reindex([cutoff_name(c) for c in CUTS])
        curve.append(
            f"{h} 年相邻五次提高门槛，平均年化上升 {int((rates.annual.diff() > 0).sum())} 次，"
            f"严重持续亏损率下降 {int((rates.persistent.diff() < 0).sum())} 次"
        )
    core = s[s.status == "常态"]
    pick = core[core.margin >= 0.30]
    coverage = t["concentration"].query("rule=='至少30%'")
    h3 = coverage[coverage.years.eq(3)]
    few = h3[h3.n < 5].sort_values("signal")
    small = "、".join(f"{r.signal.year} 年 {r.n} 家" for r in few.itertuples()) or "无"
    best = against(t, 5)
    moves = t["transition"].query("rule=='至少30%'").set_index("kind")
    lost = moves.loc["三年亏损"]
    winner = moves.loc["三年盈利或持平"]
    close_calls = pick.loc[pick.years.eq(3) & pick.terminal.le(0.7) & pick.peak12.lt(1)].sort_values("signal")
    chronic_names = table(
        ["入场年", "公司", "安全边际", "三年累计含息", "途中最大回撤", "到期后首次可回本日"],
        [
            [
                r.signal.year,
                f"{r.prior_label} {r.code}",
                pct(r.margin),
                pct(r.terminal - 1),
                pct(r.drawdown),
                str(r.recovery.date()) if pd.notna(r.recovery) else "截至观察日未见",
            ]
            for r in close_calls.itertuples()
        ],
    )
    cases = pick[pick.years == 5]
    near = cases.nsmallest(1, "terminal").iloc[0]
    top = pick[pick.years == 3].nlargest(1, "terminal").iloc[0]
    drop = t["omit"].loc[lambda x: (x.years == 3) & (x.code == top.code)].iloc[0]
    only5 = scope(t, 5, "至少30%")
    only3 = scope(t, 3, "至少30%")
    controls = [scope(t, h, "同行等量低PB") for h in (3, 5)]
    shared = t["batches"].query("month==9 and rule=='同行等量低PB'").groupby("years").overlap.sum()
    rights = t["subscriptions"].query("rule=='至少30%'").set_index("years")
    impairment = pick[
        (pick.no_rights <= 0.70) & (pick.no_rights_peak < 1) & ((pick.terminal > 0.70) | (pick.peak12 >= 1))
    ]
    new_cases = (
        "、".join(f"{r.signal.year} 年的{r.prior_label}（{r.years} 年期）" for r in impairment.itertuples())
        or "无"
    )
    plain5 = scope(t, 5, "低PB等量")
    drop_year = (
        t["comparisons"].query("rule=='至少30%' and against=='常态全体'").set_index(["month", "years"])
    )

    def diffs(rule="至少30%", ref="常态全体", key="delta", month=9):
        return "、".join(pp(against(t, n, rule, ref, month)[key]) for n in [3, 5])

    c = t["rank_ic"].query("month==9")

    def average_ic(key):
        return "、".join(f"{c[c.years == h][key].mean():+.3f}" for h in (3, 5))

    def index_comparison(h):
        f = batch_panel(t, h).dropna(subset=["annual"])
        return (
            f"{h} 年组同期沪深 300 全收益年化均值 {pct(f.csi_annual.mean())}，"
            f"中证全指全收益 {pct(f.broad_annual.mean())}"
        )

    recover = t["tail"].query("rule=='至少30%' and kind=='期末亏损'").set_index("years")
    tails = []
    for h, r in recover.iterrows():
        tails.append(
            f"{h} 年期末亏损共 {int(r.n)} 笔，随后见到回本 {int(r.recovered)} 笔，"
            f"退市回收未定 {int(r.unknown)} 笔，其余截至观察日仍未回本 {int(r.censored)} 笔"
        )
    return f"""# Lab 07　买得更便宜，能否降低长期本金损失？

**研究日期**　2026-12-15　　**行情截止**　2026-09-24　　**市场**　沪深北 A 股，人民币，税前含息

[交互试算](6-安全边际实验台.html) · [研究设计](0-研究设计.md) · [数据口径](1-数据来源与口径.md) · [完整检验表](5-完整检验表.md)

## 判断

**{judgement(t)}** 这支持用估值筛查长期重亏风险。尚无足够证据把 30% 作为最优阈值，或认定复杂估值能稳定战胜简单低估值策略。

最有用的信号是**严重持续亏损减少**。将观察月分别改为 5 月、9 月与 11 月，两个期限共六组比较，持续亏损率均低于同期常态全体。收益则更依赖起点。5 月入场持有三年的年化差为 {pp(drop_year.at[(5, 3), "delta"])} 个百分点，11 月入场持有五年为 {pp(drop_year.at[(11, 5), "delta"])} 个百分点。判断模型时应把降低损失和提高收益分开。

{key_result(t, 3)}

{key_result(t, 5)}

**永久损失不能用一次到期亏损代替。** 主要风险指标要求到期本金损失至少 30%，且最近 12 个按月观察日均未收复本金。退市后权利未定按零回收作压力估计，另用退市板块转让报价与原股票末价对照。没有将强制摘牌直接表述为股东权益已清零。

## 一、在每个历史时点重新筛选

9 月主样本覆盖 {int(sept.signal.dt.year.min())} 至 {int(sept.signal.dt.year.max())} 年。每年先找当时总市值严格超过人民币 500 亿元的普通 A 股，再用信号日之前已披露的资料估值。9 个入场年合计有 {int(sept.big.sum()):,} 个有成交且过线的公司时点，{int(sept.blocked.sum())} 个因建仓受限而没有买入，得到 {int(sept.n.sum()):,} 个可买入公司时点，涉及 {s.code.nunique()} 家不同证券。每个入场时点有机会产生 3 年及 5 年两个窗口，不能把同一公司计为两家。

- 信号为第 5 个交易日收盘，买入为第 6 个交易日收盘，观察到三年或五年后的同月第 6 个交易日。每批内等额本金，不在持有期间换股选股。入场后发生的合并按法定比例接续。
- 估值保留 Lab 06 十年剩余收益折现、历史扣非回报和八套行业参数。行业只能还原到当时有效的一级分类。利率、报表、股本和六期经济指标逐期变化。关闭短期外部信号、改变资金成本等结果见附表。
- 安全边际 = 1 − 当日收盘价 / 模型中性价值。假设估值为 100 元，报价 70 元，安全边际就是 30%。主规则选择达到或超过 30% 的常态公司。修复假设、暂缓估值分别保留。
- 每年先求入选等权组合的累计财富与年化收益，再对各入场年求平均。风险率为同批次内发生该事件的持仓比例，再对入场年平均。以下年化均为批次统计，非滚动账户复利曲线。

## 二、安全边际与回报是否呈现梯度？

![安全边际、年化含息收益与持续亏损率](figures/01_thresholds.png)

{thresholds(t)}

“全池”含不能估值的公司。“常态全体”只含通过常态规则的公司。累计与年化分别取各批次的平均值，不能直接由平均累计收益反推平均年化。“含空仓年化”在未选中任何股票时把该批资金放在零收益现金中，其余列仅统计有仓年份。回撤过半是单笔持仓在期间内从高点下跌至少 50% 的比例。

{curve[0]}。{curve[1]}。门槛越高，可选行业和公司越少。不同门槛的资金投向与覆盖年份可能不同。互斥分组结果在[检验附表](5-完整检验表.md)。

例如，5 年窗口的 20% 门槛为 {pct(scope(t, 5, "至少20%").annual)}，30% 为 {pct(only5.annual)}，50% 只有 {int(scope(t, 5, "至少50%").cohorts)} 批持仓，按空仓年现金计入后为 {pct(scope(t, 5, "至少50%").paid_or_cash)}。**折价更深没有带来单调增加的收益。**

{index_comparison(3)}。{index_comparison(5)}。两个宽基来自[中证指数](https://www.csindex.com.cn/)，同样使用含分红口径。

## 三、持有期限和入场年份

![各个入场批次表现](figures/02_cohorts.png)

{by_year(t)}

30% 规则在 9 月主样本中不足 5 家的有仓年份为 {small}。3 年组有 {int(p3.issuers)} 家不同公司，累计 {int(p3.n)} 笔持仓，其中银行 {int(p3.bank)} 笔。5 年组有 {int(p5.issuers)} 家不同公司，{int(p5.n)} 笔持仓中银行 {int(p5.bank)} 笔。同一家公司可能连续多年入选。

**少数大赢家会影响平均值。** 事后逐一删除入选公司，不重新选股。{top.signal.year} 年入选的{top.prior_label}三年含息终值为本金的 {num(top.terminal)} 倍。跨年删除该公司后，30% 组三年平均年化从 {pct(scope(t, 3, "至少30%").annual)} 降至 {pct(drop.annual)}。剔除其持仓的常态全体与入选组之间只剩 {pp(drop.delta)} 个百分点的年化差。该检验不改变原始组合。

{matching_windows(t)}

3 年组能多看到 2022 和 2023 年入场收益。要比较持有期限，应使用相同的 2015–2021 年入场批次。按预定起点切成互不重叠的完整区间，只剩 3 段和 2 段，无法从本轮历史可靠推断未来胜率。

## 四、优势来自估值还是行业配置？

**最接近的对照是同行业、同数量的低市净率组合。** 先固定模型每年在各行业入选几家，再从同批常态公司中分别挑市净率最低者。3 年有 {int(shared.loc[3])}/{int(only3.n)} 笔和模型重合，5 年有 {int(shared.loc[5])}/{int(only5.n)} 笔重合。这个对照的年化分别为 {pct(controls[0].annual)} 和 {pct(controls[1].annual)}，两个期限的严重持续亏损率都与模型相同。行业和家数来自模型，所以它只检验同行选股能力，不能当作完全独立的行业配置策略。

![改变比较对象](figures/03_controls.png)

{comparisons(t, True)}

年化差和持续风险差的单位均为百分点。风险差为负更有利。末列逐项剔除相对收益最好的一年，未重新调参。同行配权保留入选的行业权重，各行业内分散到全部常态公司。只比较同行未入选者时，缺少对照的行业从两边同时去除。

- 3 年、5 年的年化差在保持相同行业权重后为 **{diffs(ref="同行配权")} 个百分点**，改用同数量低 PB 后为 **{diffs(ref="低PB等量")} 个百分点**。
- 去除银行后的相对年化差为 {diffs("除银行30%", "除银行")} 个百分点。若同时去除其他金融公司，变为 {diffs("不含金融30%", "不含金融")} 个百分点。这里的比较只覆盖当年还有标的可选的批次。
- 每个入场年的安全边际与随后累计含息收益的平均秩相关为 {average_ic("rank_ic")}。先把两种秩各自减去同期同行均值后，平均相关为 {average_ic("within_ic")}。相关性与只买最便宜一组回答不同问题。

**在更大的常态样本中，估值排序仍有信息。** 在全部常态公司内，先控制当年行业，再扣除低 PB 排名的线性影响，安全边际与含息回报的平均偏秩相关为 {average_ic("partial_ic")}，与严重持续亏损的平均偏秩相关为 {average_ic("partial_risk")}。前者为正、后者为负，表明估值信号对排序仍有区分度。只买超过固定门槛的公司时，两个名单已经高度重合。详见[分月检验](5-完整检验表.md)。

{draw_table(t)}

4,000 次同行抽样保持各年份行业和家数。实测更优比例按收益更高、亏损率更低分别判断，持平不算胜出。对照只描述同一批历史中更换股票的结果，不能提供跨市场周期的独立验证。

不限制行业的同数量低 PB 组合，五年年化为 {pct(plain5.annual)}，严重持续亏损率 {pct(plain5.persistent)}。30% 组合年化为 {pct(only5.annual)}，两者在这一风险口径下持平。因而保留低 PB 作为后续研究的最低比较标准，不能只看模型是否跑赢全体。

## 五、永久性亏损能识别到哪一步？

![回撤、亏损和持续损失](figures/04_loss.png)

**按每 100 元初始本金衡量。** 只累计亏损持仓的本金缺口，不拿赢家收益抵销。30% 组持有 3 年、5 年的平均缺口是 {num(100 * only3.shortfall)}、{num(100 * only5.shortfall)} 元。其中符合严重持续标准的缺口是 {num(100 * only3.severe_amount)}、{num(100 * only5.severe_amount)} 元。常态全体在这个严重标准下分别为 {num(100 * scope(t, 3, "常态全体").severe_amount)}、{num(100 * scope(t, 5, "常态全体").severe_amount)} 元。五年组中单笔最大回撤仍达到 {pct(-p5.mdd)}，持有过程可能承受很大波动。

{stress(t)}

回收未定笔数仅包括已经在持有期结束前退出原市场、未完成可核实清偿的情形。近期转让报价仅使用到期前 31 天内的可见成交价，缺少近期成交时仍按零回收压力处理。保留末价只是一种情景，不保证可卖出。风险范围把未定头寸分别视为全部不符合或全部符合持续损失标准，原始分母不变。

{repair_panel(t)}

{tails[0]}。{tails[1]}。每笔在期末之后能看到的时间不同，不能用这个简单占比比较持有期限。上表固定 12 和 24 个月的跟踪窗口，无法确认后续财富的记录不进入修复率分母。

### 第三年仍亏损，继续拿两年会怎样？

{transition_table(t)}

逐笔配对 2015–2021 年同时有三年和五年结果的持仓。30% 组第三年有 {int(lost.n)} 笔亏损，其中 {int(lost.gained)} 笔到第五年已回本，{int(lost.loss)} 笔仍亏损。这 {int(lost.loss)} 笔中有 {int(lost.temporary)} 笔曾经回本又跌回去。另有 {int(winner.loss)} 笔由第三年不亏转为第五年亏损。严重持续是亏损的子集，不能与亏损行相加。

### 哪些案例提醒我们不要把高折价当成保险？

{chronic_names}

三年组共有 {int(p3.persistent)} 笔严重持续亏损，来自 {close_calls.code.nunique()} 家公司。万科两次入场是同一家公司在不同起点下的重叠持仓。[万科 2025 年年报](https://static.cninfo.com.cn/finalpage/2026-04-01/1225067794.PDF#page=32)披露结算规模和项目毛利下降、存货减值上升等因素。这是事后解释，未用来修改当年买入信号。对资产减值或资本结构转折，历史 ROE 中位数可能滞后。

五年组的 {int(p5.n)} 笔里仍有 {int(p5.losses)} 笔期末亏损，最差为 {near.signal.year} 年入场的{near.prior_label}，累计 {pct(near.terminal - 1)}。把严重损失门槛从 30% 改为 20%，保留连续未回本条件，五年严重持续亏损率从 {pct(only5.persistent)} 升至 {pct(only5.persist20)}。两个万科窗口未满五年，**不能用现有五年样本断言这些亏损已经修复**。

[海通证券换股](https://epaper.cs.com.cn/zgzqb/html/2025-03/14/nw.D110000zgzqb_20250314_2-A30.htm)和[中国重工换股](https://static.cninfo.com.cn/finalpage/2025-09-12/1224653315.PDF)分别按每股 0.62、0.1339 股追踪后继证券。乐视网等退市后仍有股东确权事项。未取得最终清偿证据的案例，不能给出“永久归零”的结论。结果只支持对长期资本受损风险的描述。

## 六、换一组假设再看

如果对可核实的配股全部放弃认购，30% 组在三年与五年分别涉及 {int(rights.at[3, "affected"])} 和 {int(rights.at[5, "affected"])} 笔持仓。平均年化变为 {pct(rights.at[3, "annual"])} 和 {pct(rights.at[5, "annual"])}，严重持续亏损率为 {pct(rights.at[3, "persistent"])} 和 {pct(rights.at[5, "persistent"])}。新增重亏案例为 {new_cases}。此项保留普通现金分红和换股。

以下均按 3 年、5 年顺序列出相对同年常态全体的平均年化差，单位为百分点。

| 变化 | 两个期限的年化差 |
|---|---|
| 原规则 | {diffs()} |
| 每侧 10 bp | {diffs(key="fee_delta")} |
| 观察改为 5 月 | {diffs(month=5)} |
| 观察改为 11 月 | {diffs(month=11)} |
| 折现率提高 1 个百分点 | {diffs("高折现率")} |
| 折现率降低 1 个百分点 | {diffs("低折现率")} |
| 统一股权成本 10% | {diffs("固定10%")} |
| 关闭外部短期变化 | {diffs("无短期外部")} |
| 严格双源样本及相应基准 | {diffs("双源严检30%", "双源严检")} |

5 年组的原始相对年化差为 {pp(best.delta)} 个百分点，剔除最有利的入场年后为 {pp(best.leave_best)} 个百分点。估值公式是用已经存在的历史经验设定的，没有冻结于 2015 年。股票池按历史时点重建解决的是当下幸存名单回推问题，不能消除参数事后设计、历史财务版本和行业分类修订带来的全部偏差。

[数据与审计](1-数据来源与口径.md) · [完整结果](5-完整检验表.md) · [复算与限制](README.md)
"""
