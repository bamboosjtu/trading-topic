# Lab 08　A 股价值陷阱识别与安全边际

[研究结论](4-研究结论.md) · [离线实验台](6-价值陷阱实验台.html) · [检验表](5-完整检验表.md)

**问题**　在各历史时点总市值严格超过人民币 500 亿元的普通 A 股中，以 20% 和 30% 安全边际为起点，排除多项经营预警的公司，能否减少未来三年、五年的长期资本损失？还能否优于同行业低市净率组合？

**结论**　按 9 月入场年等权，两档三年严重持续亏损率分别从 4.78% 降到 2.92%、从 1.74% 降到 0.00%，但年化收益都下降。五年改善不稳，30% 组原本就没有重亏事件。对低 PB 也应用相同筛选后，无法证明模型稳定降低重亏风险。

研究日为 2026-12-15，股票、分红和退出权益共同观察至 2026-09-24。主重亏口径要求到期含息损失至少 30%，且最近 12 个月逐月观察均未回本。另查持续 24 个月、到期后修复、配股和退市回收。有限样本不能确认永久性亏损概率。

## 怎样阅读

| 材料 | 可检查的内容 |
|---|---|
| [0　研究设计](0-研究设计.md) | 样本、权重、预警、风险与反证 |
| [1　指标与数据来源](1-指标与数据来源.md) | 四类预警、银行原文、报告时点、31 个行业映射和数据缺口 |
| [1b　地产漏判诊断](1b-地产漏判诊断.md) | 看到 2021 年结果后才增加的信贷与库存检查 |
| [2　历史时点与陷阱预警](2-历史时点与陷阱预警.ipynb) | 不打开未来收益，重建两档入场名单与低 PB 行业配额 |
| [3　含息收益与风险对照](3-含息收益与风险对照.ipynb) | 手算一批，检查被剔除者、同期对照、随访和随机实验 |
| [4　研究结论](4-研究结论.md) | 实际结果、反例、应用边界 |
| [5　完整检验表](5-完整检验表.md) | 逐年与分月、剔除单项、成本、股东损失、错开入场年数 |
| [6　价值陷阱实验台](6-价值陷阱实验台.html) | 离线改变期限、警报、重亏定义和入场月份，点公司名查看当时比率 |
| [证据摘要](evidence/manifest.json) · [银行核对表](evidence/banks.tsv) · [财务核对](evidence/audit.tsv) | 快照摘要、原文 URL 和 PDF 页码、双源差异和缺数 |

先在实验台选择 20%、5 年、9 月，点 2021 年查看漏判。再切换到 30%、3 年，在“剔除后盈利”里查长城汽车。两例可以分别检验漏掉风险和误删赢家的代价。

## 从已提交的证据复算

从仓库根目录运行。使用独立的 Labs 锁定环境，画图需要微软雅黑、苹方或 Noto Sans CJK SC 等中文字体。

```powershell
uv sync --project labs --frozen
uv run --project labs --frozen --offline python labs/08_A股价值陷阱识别与安全边际/run_traps.py
uv run --project labs --frozen --offline python -m unittest discover -s labs/tests -p test_value_traps.py -v
uv run --project labs --frozen jupyter lab labs/08_A股价值陷阱识别与安全边际
```

只用本 Lab 的派生财务比率和同一 Labs 域内 [Lab 07 的已提交证据](../07_A股估值安全边际历史验证/evidence/)。两档原始回报均与上轮结果逐项核对。重算不依赖前几轮未提交文件、原始 PDF、原始行情、独立 Research 环境或桌面程序。

正常写入本目录 `data/results/`。表格在 `tables/`，包括 `decisions.csv`、`positions.csv`、`batches.csv`、`summary.csv`、`simulation.csv`、`tracking.csv` 等。加 `--publish` 才把生成的主文、附表、图表和 HTML 同步回本 Lab。已发布的证据单独锁定。

## 从原始档案完整核验

先有 [Lab 07 的本地完整档案](../07_A股估值安全边际历史验证/README.md)，包括原始报表、宏观发布和股本事件、规范化财务和股票池。该模式复算安全边际和补充财务数据，股东持有路径从上轮冻结的派生结果读取。如需从每日行情重建财富路径，请先按上轮说明单独复核。以下补充采集与重建均只写入 Lab 08 本地目录。

```powershell
$folder = 'labs/08_A股价值陷阱识别与安全边际'
uv run --project labs --frozen python "$folder/collect08.py" cn --online
uv run --project labs --frozen python "$folder/collect08.py" em --online
uv run --project labs --frozen python "$folder/collect08.py" sina --online
uv run --project labs --frozen --with pypdfium2==5.11.0 python "$folder/run_traps.py" --rebuild
```

- 只有显式追加 `--online` 才让采集脚本请求缺少的资料。分来源串行、有限重试，遇到拒绝访问或限频停止。PDF 首次解析额外需要 pypdfium2，常规离线复算无需该包。原始 PDF 和大量财务文件不随仓库分发。
- 以原始 PDF 摘要区分提取缓存。重建稿放在 `data/recreated/`，数值或来源摘要改变会停止发布。线上门户可能回修旧记录，原始资料重新下载不保证还原当天的结果。
- `data/bank_audit.csv` 留存逐期原始比对，`data/field_audit.parquet` 留存三方金额与差异。手工比对按[银行原文修订记录](bank_review.tsv)、[比较期补充表](supplements.tsv)和[第三方检查表](bank_supplemental_checks.tsv)执行。

## 实现与测试

- [财务时钟](accounts08.py)、[银行原文](bank08.py)、[宏观序列](cycles08.py)和[派生指标](derive08.py)处理信号日以前的资料。
- [预警](risk08.py)和[组合](book08.py)不接收未来财富。[含息结果](measure08.py)、[独立诊断](diagnostics08.py)、[地产补充](property08.py)在权重冻结后接上回报。
- [离线输入](evidence08.py)、[全流程核对](study08.py)、[计算入口](run_traps.py)和[本域测试](../tests/test_value_traps.py)可单独运行。

[返回 Labs 索引](../README.md)
