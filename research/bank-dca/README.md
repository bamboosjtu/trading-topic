# 银行股定投研究

本目录是独立、可复现的 Research 项目，不是产品库，也不依赖 Labs 环境。

## 结构

```text
research/bank-dca/
├── pyproject.toml
├── uv.lock
├── src/bank_dca_research/
│   ├── analysis.py
│   ├── data_fetch.py
│   ├── verify_returns.py
│   └── build_report.py
├── tests/
├── data/
└── report/
```

`data/` 保存研究快照和校验结果，`report/` 保存由研究代码生成的报告与图表。产品不得在运行时读取这些目录。

## 复现

从仓库根目录运行：

```powershell
uv sync --frozen --project research/bank-dca
uv run --project research/bank-dca python -m unittest discover -s research/bank-dca/tests -v
uv run --project research/bank-dca bank-dca-fetch
uv run --project research/bank-dca bank-dca-verify
uv run --project research/bank-dca bank-dca-report
```

首次检出自带[固定快照清单](data/manifest.json)。四份原始 CSV 按仓库策略在本地重建。抓取入口固定到 2026-07-20，从清单中的腾讯、新浪、中证和上交所来源重建输入。已拥有该版四份 CSV 的使用者，也可把文件置于本目录的 `data/` 后直接执行校验。

清单的 `sha256_lf` 给出每份 CSV 的 SHA-256，使用 UTF-8 BOM，计算时将 CRLF 统一为 LF。抓取结果在临时目录全部匹配后才写入正式数据目录。校验及报告入口均会核对内容。如果上游修订同一天的数据，错误会指出文件名和实得哈希。此时应使用与清单匹配的归档副本。新研究截止日应建立新版本并评审差异。

复算后可将生成的《七家银行与基准回测报告》与 Git 中的同名报告比较。固定样本应含 10 行、分红审计 9 行、滚动胜率 21 行。报告比较使用表格展示精度，输入身份由清单哈希确认。
