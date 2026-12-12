# Lab 02：行业走势相关性研究

## 实验目标

1. 研究 A 股股票与 ETF 标的的行业分类获取方法；
2. 以最后完整交易日的总市值选出 A 股市值最大的十个申万一级行业；
3. 研究这些行业与沪深300、中证500的日收益率相关性；
4. 汇总方法、结果、限制与后续研究建议。

## 文件

| 文件 | 职责 |
| --- | --- |
| `1-标的行业分类.ipynb` | 构造申万一级行业股票分类、市值快照和 ETF 行业初筛，执行质量检查 |
| `2-前十行业与大盘相关性.ipynb` | 计算前十行业与两个宽基指数的 Pearson/Spearman 相关、beta 和 60 日滚动相关 |
| `3-总体研究结论.md` | 汇总数据口径、主要发现、解释边界和下一步建议 |
| `build_notebooks.py` | 以可审阅的 Python 源生成两个 Notebook；不负责研究数据获取 |

可再生数据与图表写入本目录的 `data/`，由仓库 `.gitignore` 排除。

## 运行

从仓库根目录可分别执行两个 Notebook。

```powershell
uv sync --project labs
uv run --project labs jupyter nbconvert --to notebook --execute --inplace `
  "labs\02_行业走势相关性研究\1-标的行业分类.ipynb" `
  --ExecutePreprocessor.timeout=900
uv run --project labs jupyter nbconvert --to notebook --execute --inplace `
  "labs\02_行业走势相关性研究\2-前十行业与大盘相关性.ipynb" `
  --ExecutePreprocessor.timeout=900
```

默认模式下，两个 Notebook 都读取仓库中的[历史行业选样快照](snapshots/2026-07-29/industry_selection.json)。分类 Notebook 可离线重放选样，相关性 Notebook 另行取得研究区间的指数历史。结果写入 `data/analysis/2026-07-29/`。

快照取自提交 `b4ece13` 已保存的两个 Notebook 输出，保留前十行业的代码、排名、成分数、市值和已发布的占比精度。原始 5,200 条逐股分类和报价未随仓库分发，这份归档支持重现当时的选样。

实时刷新时，在目标交易日收盘后设置环境变量 `LAB02_REFRESH_DATE` 为当天的 `YYYY-MM-DD`，再运行分类 Notebook。程序核对上海采集时间、成分计入日期、腾讯收盘时间及 ETF 来源日期，使用当日收盘总市值。每次采集写入 `data/refresh/<目标日>/<运行目录>/`。清除该环境变量即可回到历史模式。

## 固定研究口径

相关性分析先检查原始报价的日期、重复行、空值和非正价格，再检查 10 个行业与 2 个宽基是否齐全。逐对核对日对数收益的共同日期，每组至少覆盖归档研究中的 1,328 个观测。任一检查失败都会保留上一次通过检查的历史行情和质量表。

- 市值快照：2026-07-29 收盘；
- 历史区间：2021-01-01 至 2026-07-29；
- 股票行业：申万一级行业；
- 市值：腾讯当前总市值乘以 `昨收/现价`，回推至最后完整交易日；
- 相关性：日对数收益率 Pearson 为主，Spearman、beta 与 60 日滚动相关为辅；
- ETF 分类：双源清单加名称关键词初筛，正式结论仍需核验跟踪指数和基金法律文件。

本实验不构成投资建议。
