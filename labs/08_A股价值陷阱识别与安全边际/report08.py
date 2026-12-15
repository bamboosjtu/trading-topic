"""把通过校验的持仓、权重和对照表渲染成研究结论，不手工编辑结果文件。"""

from __future__ import annotations

from tables08 import (
    ORDER,
    cases,
    cash_split,
    company_hit,
    comparison,
    denominators,
    factor_table,
    followup,
    highlights,
    influence,
    ladder,
    months,
    number,
    patterns,
    pct,
    peer_sensitivity,
    post_all,
    pp,
    severity,
    shifts,
    simulations,
    stress,
    summary,
    table,
    time_windows,
    yearly,
    yearly_sources,
)

INTRO = """**研究日**　2026-12-15　　**共同截止日**　2026-09-24　　**市场**　沪深北普通 A 股，人民币，税前分红再投资"""


def findings(t):
    main = t["summary"].query("month==9").set_index(["cut", "years", "rule"])
    hit = t["hit"].query("month==9 and method=='keep'").set_index(["cut", "years"])
    sep = t["positions"]
    sep = sep[sep.signal.dt.month.eq(9) & sep.base]
    first, second, third, _fourth = [hit.loc[(c, h)] for c, h in ORDER]
    a, b, c, d = [main.loc[(k, h, "keep")] for k, h in ORDER]
    o3 = main.loc[(30, 3, "base")]
    o5 = main.loc[(20, 5, "base")]
    p3, p5 = main.loc[(30, 3, "pb_clean")], main.loc[(30, 5, "pb_clean")]
    x = sep[(sep.cut == 30) & (sep.years == 3)]
    largest = x[~x.keep].nlargest(1, "terminal").iloc[0]
    omission = t["issuer"].query("cut==30 and years==3").set_index("code").loc[largest.code]
    case5 = sep[(sep.cut == 20) & (sep.years == 5) & sep.risk & sep.keep].sort_values("terminal")
    missed = table(
        ["入场年", "公司", "安全边际", "警报数", "五年累计含息", "期内最大回撤", "入场时信号"],
        [
            [
                r.signal.year,
                r.prior_label,
                pct(r.margin),
                r.score,
                pct(r.terminal - 1),
                pct(r.drawdown),
                r.why or "没有触发",
            ]
            for r in case5.itertuples()
        ],
    )
    outcomes = t["batches"].query("month==9 and years==5 and cut==20 and year==2021").set_index("rule")
    before21, after21 = outcomes.loc["base"], outcomes.loc["keep"]
    trace = t["tracking"].query("kind=='risk' and months==24").set_index(["cut", "years", "rule"])
    development = t["property"].query("years==5 and cut==20").set_index("test")
    july = t["credit"][t["credit"].month_key.eq("2021-07")].iloc[0]
    records = t["attribution"].set_index(["cut", "years", "metric"])
    delta = records.loc[(30, 3, "annual")]
    subset = sep[(sep.cut == 20) & (sep.years == 5) & sep.margin.lt(0.30)]
    details = sep[(sep.cut == 20) & (sep.years == 3) & sep.risk].copy()
    single = t["hit"].query("month==9 and cut==20 and years==3").set_index("method")
    draw = t["simulation"].query("mode=='sector' and metric=='risk'").set_index(["cut", "years"])
    all_perf = t["summary"].set_index(["month", "cut", "years", "rule"])
    sample = all_perf.loc[(5, 20, 5, "base")]
    sample_kept = all_perf.loc[(5, 20, 5, "keep")]
    m5 = sep[(sep.cut == 30) & (sep.years == 5) & sep.keep]
    return f"""# Lab 08　价值陷阱筛选能减少长期亏损吗？

{INTRO}

[交互实验台](6-价值陷阱实验台.html) · [完整检验表](5-完整检验表.md) · [指标与数据来源](1-指标与数据来源.md) · [研究设计](0-研究设计.md)

## 判断

**能减少部分三年重亏。五年结果不足以证明经营预警能进一步降低永久性亏损风险。** 在 20% 和 30% 安全边际下，5 月、9 月、11 月入场的六组三年对照都出现了更低的严重持续亏损率。9 月主样本两档年化收益都下降了。换成已排除同类风险的低市净率组合，模型没有稳定的风险优势。

本轮把资产质量、盈利中枢、债务压力和行业供需分成四类。**同一时点触发至少两类，才从原名单剔除**。不按结果重选阈值。年度分组内先等额持股，剔除的资金均分给留下的公司。每年是一笔独立本金，批次间等权。安全边际至少 20% 包含至少 30% 的持仓。

{highlights(t)}

“重亏”指到期含息本金损失至少 30%，且最近 12 个按月观察日都未回本。它能识别持续的资本损失，不能确定最终永远无法回本。重亏率按年平均，持仓和重亏笔数按证券和入场日合计。低 PB 组与筛后组合有相同的年度、行业及各行业家数。“同筛低 PB”在排序前也排除相同的风险警报。

![安全边际、筛后与同行业低 PB 的年化和重亏率](figures/01_cost.png)

## 一、筛掉了什么，又错过了什么？

按每个历史信号日的总股本与未复权 A 股收盘价重建超过 500 亿元的股票池，沿用上一轮合资格的常态估值。安全边际为 1 减去信号价除以中性价值。每年 9 月第 5 个交易日收盘观察，第 6 个交易日收盘进入，同月第 6 个交易日观察到期财富。三年组有 2015–2023 年的 9 批，五年组有 2015–2021 年的 7 批。

{company_hit(t)}

- **20% 门槛，三年。** 从 {int(first.total)} 笔里剔除 {int(first.n)} 笔，命中 {int(first.caught)} 笔重亏，还有 {int(first.missed)} 笔漏判。被剔除的公司中有 {int(first.up)} 笔到期盈利。重亏率下降的同时，普通期末亏损率从 {pct(main.loc[(20, 3, "base")].loss)} 升到 {pct(a.loss)}。按每 100 元初始本金累计亏损头寸的缺口，从 {number(100 * main.loc[(20, 3, "base")].loss_amount)} 元变为 {number(100 * a.loss_amount)} 元。
- **30% 门槛，三年。** 全部 {int(second.cases)} 笔重亏只来自 {int(second.affected)} 家公司。民生银行一次、万科 A 两次。它们都被识别，但在 {int(second.n)} 笔被剔除的持仓中，仍有 {int(second.up)} 笔盈利。年化从 {pct(o3.annual)} 降至 {pct(b.annual)}，取舍很明显。
- **20% 门槛，五年。** 仅避开 {int(third.caught)}/{int(third.cases)} 笔重亏。若直接按持仓计数，重亏比例反而从 {pct(o5.cases / o5.positions)} 升到 {pct(c.cases / c.positions)}。年度等权的轻微改善不能解释为一笔新投资的损失概率稳定下降。
- **30% 门槛，五年。** 原组已经没有重亏可供识别。筛后 {int(d.positions)} 笔中仍有 {int(d.losers)} 笔亏损，最深单笔回撤 {pct(m5.drawdown.min())}。观察到零笔重亏，不能据此计算出零风险。2022、2023 年两次万科重亏均还没有五年结果。

**错过的最大赢家是{largest.prior_label}。** {largest.signal.year} 年入选时，它触发了{largest.why}。随后三年含息终值达到本金的 {number(largest.terminal)} 倍。两边同时去掉这家公司后，30% 组三年筛前后年化差从 {pp(b.annual - o3.annual)} 个百分点缩小到 {pp(omission.annual_gap)} 个百分点。这项反证没有改写正式持仓。

## 二、五年的漏判为什么集中在 2021 年？

![按入场年追踪避开了几笔、还有几笔](figures/02_vintages.png)

20% 五年组的 {int(o5.cases)} 笔重亏中，{int(subset.risk.sum())} 笔来自安全边际 20% 到不足 30% 的区间。筛后剩下的 {len(case5)} 笔全部来自 2021 年。同年持仓从 {int(before21.n)} 家缩到 {int(after21.n)} 家，重亏仍有 {int(after21.count_risk)} 家，因此该批重亏率从 {pct(before21.risk)} 升到 {pct(after21.risk)}。

{missed}

这四家地产公司在入场时都没有触发主规则。近期成交和整体到位资金的累计同比仍较强，表面现金覆盖也不差。上汽集团当时只提示扣非回报走弱。对行业融资条件转折，历史报表和多期均值可能反应过慢。对周期低谷，盈利下滑又可能只是暂时的。两种误判在同一次回测中同时出现。

### 信用和库存拐点的事后检查

[国家统计局 {july.month_key} 原表]({july.url})在 {july.released.date()} 已经公布。房企到位资金中的国内贷款同比为 {july.credit:.1f}%，商品房待售面积同比为 {july.inventory:.1f}%。前者转负、后者转正，同时提示融资和消化存量的压力。

看到漏判之后再增加这一行业条件，20% 组五年重亏率由 {pct(c.risk)} 变为 {pct(development.at["credit", "risk"])}。效果与直接去掉所有地产持仓相同。再要求净债务或其他应收款达到归母权益时为 {pct(development.at["burden", "risk"])}，同时要求连续两次行业信号时回到 {pct(development.at["two", "risk"])}。**是否使用最后一次发布足以改变结论。** 这条诊断值得在新周期观察，不纳入主模型。[补充设计](1b-地产漏判诊断.md)

## 三、四类预警各起了什么作用？

在 20% 组三年的 {len(details)} 笔重亏中，行业供需单独标到 {int(single.at["I", "caught"])} 笔，盈利中枢 {int(single.at["E", "caught"])} 笔，资产质量 {int(single.at["A", "caught"])} 笔，债务压力 {int(single.at["D", "caught"])} 笔。各类有重合，不能相加。拿掉行业供需预警，另外三类仍按至少两项剔除，重亏率由 {pct(a.risk)} 变为 {pct(main.loc[(20, 3, "except_I")].risk)}。

债务预警单独触发 {int(single.at["D", "n"])} 笔，其中 {int(single.at["D", "up"])} 笔后来盈利。这个结果说明本轮债务阈值辨别力有限。开发商的表外责任、货币资金受限、项目公司少数股东资金，以及银行授信可续性都未被完整观测。不能只据此放松对债务的尽调。

### 从少亏到总回报

{cash_split(t)}

每批投入 100 元，只把被排除部分放在现金，单独加总少亏的钱和错过的盈利。这两项按整个持有期累计，净差按未舍入数字计算。最后两列给出折成年化的结果。留现金能减少风险敞口，未必改善回报。

## 四、与同行业低 PB 比，还剩多少优势？

{comparison(t)}

差值均为筛后安全边际组合减表中对照，单位是百分点。重合按逐笔持仓计算。同一天、同一行业、相同持股数下，通过相同风险复核的低 PB 与 30% 组合，三年重合 {int(p3.overlap)}/{int(b.positions)} 笔，五年重合 {int(p5.overlap)}/{int(d.positions)} 笔。两者的三年及五年重亏率相同。20% 组三年，采用同样警报的低 PB 重亏率为 {pct(main.loc[(20, 3, "pb_clean")].risk)}，低于估值组合的 {pct(a.risk)}。

按原家数构建同行低 PB，再对原有名单直接剔除，可以观察风险筛选在另一种选股法上是否有用。直接剔除后未必还有相同的持股数或行业权重，因而只作诊断。严格匹配的同行策略先按保留组合的家数分行业，再从全部常态股中按当时 PB 从低到高买入。为检验估值的作用，它不要求满足安全边际门槛。

{shifts(t)}

先把原候选按筛后行业配权，行业内仍持有原来全部入选者，再只保留通过预警筛选的公司。两步之差分别对应行业配置、同行选择。以 30% 组三年为例，行业权重变化对应年化差 {pp(delta.sector)} 个百分点，同行选择对应 {pp(delta.within)} 个百分点。分解依赖先后顺序，仅用于诊断。

在原安全边际候选内，逐年逐行业随机保留相同家数。4,000 次重排中，30% 组三年实际重亏率比 {pct(draw.at[(30, 3), "beat"], 1)} 的随机组合更低，与 {pct(draw.at[(30, 3), "tie"], 1)} 持平。20% 组五年持平比例为 {pct(draw.at[(20, 5), "tie"], 1)}。如果某个行业几乎没有替代公司，重排很难创造额外信息。

## 五、哪些损失后来修复了？

{followup(t, True)}

“可跟满”要求重亏后还能继续观察完整 24 个月。回本以可卖出日的含息财富重新达到初始本金为准。表中最后两列允许使用截至共同截止日的全部后续时间，不能将观察短的持仓与早期持仓等同比较。

- 20% 组三年原有 {int(first.cases)} 笔重亏，只有 {int(trace.loc[(20, 3, "base")].complete)} 笔可以再看两年，其中 {int(trace.loc[(20, 3, "base")].unrecovered)} 笔在两年内仍未回本。民生银行 2019 年的持仓在三年时符合重亏标准，此后到 2025 年才出现回本机会。
- 20% 五年组到期重亏还能跟满两年的只有 {int(trace.loc[(20, 5, "base")].complete)} 笔。原组和筛后组的跟踪数据都不足以判断永久损失。主样本的原候选、保留组与同行低 PB 持仓没有回收未定的退市事件，不能用它们估计清偿归零的概率。
- 将重亏门槛改为损失 20%，其余条件不变，30% 组三年筛后风险为 {pct(b.risk20)}。若放弃可核实配股，按原 30% 损失线，风险为 {pct(b.right_risk)}。单个定义下的零事件对假设敏感。

## 六、研究判断的适用边界

![各月份风险与年化差值](figures/03_months.png)

最明显的反例是 5 月入场、20% 安全边际、持有 5 年。剔除后重亏从 {int(sample.cases)} 笔减到 {int(sample_kept.cases)} 笔，重亏率却从 {pct(sample.risk)} 升到 {pct(sample_kept.risk)}。其中 2015 年同一笔重亏，剔除后分母由 6 家减到 2 家。每期持股数和集中度必须与风险率一起看。

**本轮保留“触发两类就进一步查证”的研究用途。** 对银行应追查不良生成、拨备、资本补充与存款稳定性。对重资产公司应核实应收和存货可收回金额、债务到期安排及可动用现金。供需走弱时再判断它是短期库存周期还是融资条件与终端需求发生了持久变化。当前资料不支持把两项警报直接固化为一律不买的规则。

估值模型和警报都在既有历史经验上提出，部分失败案例在本轮开始前已经知道。3 年、5 年窗口交叠，按同一 2015 年起点只剩三个和两个互不重叠的完整窗口。原始报告存在修订，部分减值与利息指标需要滞后一年。结果属于有条件的历史描述，不能据此估算未来精确胜率。

[四类指标和门槛](1-指标与数据来源.md) · [逐年及压力结果](5-完整检验表.md) · [复算入口](README.md)
"""


def appendix(t):
    return f"""# Lab 08　价值陷阱完整检验表

{INTRO}

[结论](4-研究结论.md) · [数据口径](1-指标与数据来源.md) · [交互复核](6-价值陷阱实验台.html)

除入场月份检验外，统一用 9 月。所有差值以百分点表示，按未舍入数据计算，重亏率降低为负。主门槛用至少 20%、至少 30%，重亏指期末损失 ≥30% 且最近 12 个月逐月未回本。没有可计算的分母用“—”表示，不填成零次观察。

## 1　主组合与同行基准

{summary(t, ["base", "keep", "drop", "cash", "same_mix", "original_mix", "pb_before", "pb", "pb_clean", "pb_trim"])}

每年等本金，年内初始权重相同。无股时留零收益现金，重亏率和亏损率按该批资金初始权重计算，现金权重当期贡献为零。主组合四组均有逐年持仓。“被剔除”按同批被剔除公司等权持有，空批计现金。配权或留现金试验按标明的权重处理。亏损缺口为每笔损失不足初始本金的部分之和除以总初始本金，不用盈利抵减。

{denominators(t)}

按笔比率按原始持仓数计算，按年比率先算每次入场比例再平均。最深回撤是单笔极值。四个组合的同行对照共享行业构成，不能视为独立选时。

## 2　每年入场

{yearly(t)}

低 PB 和同筛低 PB 均匹配筛后逐期行业家数。后者在各行业内先排险再排序，遇 PB 相同按代码升序。重合按同时入选同一证券计算。逐年持仓明细见[交互页](6-价值陷阱实验台.html)。

## 3　个股失误和四类警报

{cases(t)}

这里包含 20% 门槛的全部严重持续亏损。30% 子集可按安全边际列查看。同一公司不同年和不同持有期不去重。触发两个子条件但同属一个风险维度时只给一票。

{company_hit(t, True)}

“单项”只要求该项触发，识别比例为命中数除以全部重亏，命中/触发为有重亏的警报数除以触发数。同一证券可以触发多项，不能把单项命中相加。“触发后盈利”指到期财富严格高于初始本金，不保证跑赢对照。

{factor_table(t)}

“取消”逐次拿掉一项，剩余三项仍需触发两项。末两列为取消后的结果减主规则。只比较当期发生的集合变化，不能解释成独立因果效应。

## 4　同业、数量与集中度

{comparison(t)}

{shifts(t)}

先把原候选按照筛后行业权重重新配比，行业内全部持有并等权。先后两步的差异为行业配置、同行选择。对照顺序改变可能给出不同归因。

{simulations(t)}

随机试验仅在原安全边际组内抽签，种子为 20261215 加门槛整数乘 100 再加年数。每次对同一证券跨年共用优先级。严格优于才算胜出，绝对差不超过 10⁻¹² 视为平局。分位数描述既有样本的重排结果，不能当作未来收益置信区间。

## 5　时间与参数扰动

{months(t)}

5 月和 9 月分别有 9 个三年和 7 个五年入场批次，11 月各少 1 批。11 月最后入场年为 2022 年和 2020 年。不能用三个月份的合计笔数放大独立事件数。

{time_windows(t)}

前段为 2015–2018 年，后段从 2019 年起。共同年份均为 2015–2021 年。至少五家要求筛后有 5 家以上含 5 家。错开 j 年从 2015+j 年起，每隔完整持有年数再投一批。最后一列按未相互抵销的本金缺口计算。

{influence(t)}

对照原安全边际组。每次剔除一个入场年，或把某家公司从两组所有历史年份中同时移除。其余每年重新等分，不补入其他公司。若某批次变空按现金计。全部结果为极值范围。

{summary(t, ["subset", "subset_keep", "one", "keep", "three", "strict", "strict_keep", "full", "full_keep", "single", "bank", "bank_keep", "rest", "rest_keep", "finance_out", "finance_keep", "property_out", "property_keep", "high", "high_keep", "low", "low_keep"])}

窄档为 20% 至不足 30%。严检采用 Lab 07 的权益、扣非及年报交叉验证条件。“四类可检验”表示每类至少一个分项可作判断，不能保证每个分项都有数据。“允许单源诊断”放开单源限制，仍排除未解决的矛盾。股权成本升降 1 个百分点的版本重新选择原候选，保持警报不动。去掉一个行业后某些年份可能没有股票。

## 6　永久性亏损风险的多个观察尺度

{severity(t)}

前三个风险列都要求最近 12 个月逐月未回本。持续 24 月指标按期末损失至少 30% 计算。回撤过半按期间运行高点计算。“重亏缺口”只合计符合主重亏定义的持仓本金损失。未决回收两列保留原分母，分别作为没有和有重亏的压力情景。

{stress(t)}

每侧 10 bp 按买入成本 1.001、卖出收入 0.999 计。放弃配股、原复权链和复核链均沿用前一轮的独立财富路径。未完成清偿的头寸主情景以零估值，另看退市板块近 31 日成交报价和未摘牌前末价。路径提示为分配或行情需注意的持仓初始权重。

{followup(t)}

延长期内曾经在可卖出日收回起始本金，记为回本。完整跟踪与不完整相加为该类期末总笔数。“至截止曾回本”与“截止仍未回本”允许不同跟踪长度。不完整未见修复只说明截至样本尾部仍未观察到。

{ladder(t)}

同一门槛、同一公司、同一入场日逐笔配对，共同窗口 2015–2021 年。第三年重亏是亏损的子集。“转为重亏”为第三年未触及严重标准、第五年满足标准。“途中回本又亏”指第三年亏损、其后有过可卖出日回本、第五年仍亏损。

## 7　保留现金的代价

{cash_split(t)}

每批 100 元起始本金。分解只计算剔除仓位，留现金净差为少亏减去错过的盈利，以持有期累计元计。均分给保留股票时，原资金转投后的收益会另行产生。

## 8　地产事后压力诊断

[事后诊断的提出时间与范围](1b-地产漏判诊断.md)

{yearly_sources(t)}

{peer_sensitivity(t)}

以上为 20% 组，额外排除规则只加在主筛后。30% 组通过主筛的 9 月持仓没有额外变化。净债务按能核实的披露列项估算，其他应收与净债务各自除以归母权益，任一达到 100% 视为重负担。同比使用官方发布时的原值。阳性个案集中在已知的同一轮下行。

{post_all(t)}

扩大至全部常态地产公司，逐笔检查单期行业加企业负担。原来没有达到安全边际的公司也纳入此处的行业检验。这里只统计识别率和误删，不能改写原策略的样本。

## 9　全部触发组合

{patterns(t)}

A 表示资产质量，E 表示盈利中枢，D 表示债务，I 表示行业。此表按逐笔累计而非组合跨年收益统计。无触发与缺项的区别见[覆盖率](1-指标与数据来源.md)和[实验台](6-价值陷阱实验台.html)。

[返回研究结论](4-研究结论.md)
"""
