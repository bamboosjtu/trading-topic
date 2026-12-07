# 2026-12-07 架构、代码质量与文档质量评审

> **代码基线**：`main` @ `2877c36`（修复前）；修复提交见下方对照表。
> **评审日期**：2026-12-07
> **范围**：`src/desktop` 全部生产代码（22,374 行 / 77 文件）、文档与质量门禁。
> **方法**：通读源码与文档 + 本地执行门禁 + 针对门禁本身的取证；联网 smoke 未执行。

## 1. 修复前结论

| 维度 | 评分 | 主要问题 |
| --- | --- | --- |
| 架构设计 | 6.5 / 10 | 域隔离门禁在 Windows 空转（P0）；`AppService` 1,582 行混合六类职责；IPC 契约四份副本、字节串通道、handler 零参数校验；实盘行情补齐逻辑两份实现 |
| 代码质量 | 7 / 10 | 汇总与明细两套聚合；108 处不可追溯的 `P1-x/P2-x` 标签；7 个文件混用 CRLF；无 lint/格式化配置；无 CI |
| 文档质量 | 6 / 10 | `ARCHITECTURE.md` 把已实现的停复牌写成"未接入"、ETF 主备源写反；`review.md` 数字过期且与数据源文档矛盾；缺发布手册、ADR 与第三方许可 |

## 2. 逐项修复与提交对照

| 问题 | 修复提交 | 结果 |
| --- | --- | --- |
| P0 域隔离门禁空转 | `fix(gates)` | 改用 `fileURLToPath`、断言扫描文件数 > 0、补脚本单测；日历门禁不再静默丢弃损坏文件 |
| IPC 四层样板 / 零参数校验 / 无错误码 | `refactor(ipc)` | `shared/ipcChannels.ts` 单一通道注册表；`shared/ipcValidation.ts` 入口校验；`shared/apiError.ts` 信封 + 渲染侧 `ApiError(code)` |
| `AppService` 上帝对象 / 行情补齐双实现 | `refactor(services)` | 拆为 catalog/backtest/live/ledger/dividend/evidence 六个服务，`appService` 仅组合；新增 `livePriceSync` 单一实现 |
| 汇总与明细两套聚合 / 占位默认值 | `refactor(domain)` | `simulateBacktest` 单次遍历产出 `detailRows`；返回类型排除证据字段，由服务层注入 |
| 评审轮次标签 / EOL 混用 | `chore(comments)` | 删除 108 处标签；新增 `.gitattributes` 并统一 LF |
| 同步写盘 / 日志无上限 / 调整口径 / 启动崩溃无落盘 | `fix(storage)` | 导出改异步写；日志保留 5,000 条；实盘行情拒收前复权快照；`crash.log` + 未捕获异常处理 |
| 自动保存竞态 / 防抖 / 查询键 / 日历校验 / 白屏 | `fix(renderer)` | 串行保存队列 + 卸载冲刷；关键字 300ms 防抖；`queryKeys` 统一；日期选择器使用官方休市日；`RouteErrorBoundary` |
| smoke 证据混写 / 失败无痕 / 日期敏感 | `chore(quality)` | artifact 拆 `observed`/`simulated`；失败也落盘；交易日由官方日历推导 |
| 无 lint/CI | `chore(quality)` | ESLint 9 + Prettier + `.editorconfig`；Windows CI 覆盖两道门禁、typecheck、lint、test、build |
| CSS token 与设计文档相反 | `chore(quality)` | `:root` 语义变量投入 85 处替换（var 使用 9 → 94 处）；DESIGN_SYSTEM 与实现对齐 |
| 产品名混用 | `chore(naming)` | 统一为"攒股收息"，appId/可执行文件名保持不变 |
| 文档漂移 / 缺发布运维资料 | `docs(...)` | 重写架构与 README，新增评审归档、ADR、RUNBOOK、许可与测试分层说明 |

## 3. 验证结果

| 命令 | 结果 |
| --- | --- |
| `npm run typecheck` | PASS |
| `npm run lint` | PASS（0 error） |
| `npm test` | PASS：25 个文件 / 304 项 |
| `npm run check:domain-boundaries` | PASS，扫描 108 个文件（此前扫描 0 个） |
| `npm run check:market-calendar` | PASS（2026 official；2027 仍 pending） |
| `npm run build` | 本机 renderer 阶段因 esbuild 临时文件 `Access is denied` 失败，main/preload 构建成功；疑为环境问题，已放入 CI 验证 |
| `npm run smoke:market-data` | 未执行（真实联网且会覆盖证据文件） |

## 4. 未关闭风险

1. `npm run build` 在评审机上未能复现通过；CI 首次运行前不得宣称发布门禁已验证。
2. 联网 smoke 仍是人工步骤，最后一次成功证据为 2026-08-09；上游接口变化只能靠发布前重跑暴露。
3. 2027 年度休市安排未发布，跨年后构建会被日历门禁阻断（有意行为）。
4. 页面级强调色仍有约 130 个未 token 化；它们是装饰色，不影响语义变量。
5. 未做端到端 UI 走查与外部数据对账；本次结论基于源码、单测与门禁输出。
