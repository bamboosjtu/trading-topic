# 2026-12-07 架构、代码质量与文档质量评审

> **代码基线**：`main`（第二轮修复后）
> **评审日期**：2026-12-07
> **范围**：`src/desktop` 全部生产代码、文档与质量门禁。
> **方法**：通读源码与文档 + 本地执行全部门禁（含真实联网 smoke 与打包）。

## 1. 本轮结果

本轮评审提出的 **36 项问题（1 P0 / 9 P1 / 26 P2）已全部关闭**，按"只保留仍存在"
的归档要求，已关闭项不再逐一列出；修复对应关系见提交 `5cda198` 之后的历史。

第二轮补充修复（相对首轮报告）：

- 构建失败定位为 Vite `esbuild-transpile` 把 >1MB 产物写入临时目录后删除失败；
  renderer 改用 `target: esnext` + terser 后构建与便携打包均通过；
- 重跑真实联网 smoke（2026-12-07，15 项检查全部通过，`observed`/`simulated` 分段）；
- 装饰色从 194 处 / 131 种降到 125 处 / 111 种，并新增颜色漂移门禁；
- 新增打包内容门禁（Electron/Chromium 许可、asar 入口、原生模块解包）并在本机验证；
- 新增 IPC 入口测试（来源校验、信封、通道覆盖）与渲染错误边界/防抖测试，
  覆盖率阈值纳入 CI；
- 新增真实 Electron 启动冒烟脚本、CI 的 build/package 步骤与每月日历监控。

## 2. 未关闭问题

| # | 严重度 | 问题 | 现状 | 关闭条件 |
| --- | --- | --- | --- | --- |
| 1 | P2（外部依赖） | 2027 年度官方休市安排未发布 | `2027.json` 为 `pending_official_schedule`；跨年构建会被有意阻断；`desktop-calendar-watch` 每月检查并提醒 | 上交所公告发布后录入年度 JSON 并跑通日历门禁 |
| 2 | P2（发布验收） | Windows Low 完整性下的便携包启动失败 | 本机 Low 进程创建 Chromium 沙箱窗口站时收到 Win32 错误 5，随后以 `0x80000003` 退出。普通完整性对照已验证 renderer → IPC → SQLite。发布脚本与 CI 均解压成品 ZIP，直接启动其中的 EXE | 以实际 Low 进程启动便携 EXE，验证沙箱、IPC 和 SQLite |
| 3 | P2（人工步骤） | 端到端 UI 走查与外部对账未做 | 启动链路已自动化，但五个页面的交互/可访问性走查、与成交单或公告的对账仍需人工执行 | 完成一次走查清单与至少一个标的的对账并留档 |

## 3. 验证结果

| 命令 | 结果 |
| --- | --- |
| `npm run check:market-calendar` | PASS（2026 official；2027 pending） |
| `npm run check:domain-boundaries` | PASS，扫描 135 个文件 |
| `npm run check:css-colors` | PASS（125 处 / 111 种，基线锁定） |
| `npm run typecheck` | PASS |
| `npm run lint` | PASS（0 error） |
| `npm run test:coverage` | PASS：30 个文件 / 319 项；逻辑层 80.6% lines / 76.9% branches |
| `npm run build` | PASS（renderer esnext + terser） |
| `npm run check:package` | PASS（许可文件、asar 入口、better-sqlite3 解包） |
| `npm run smoke:market-data` | PASS：2026-12-07，15 项检查，证据已更新 |
| `npm run pack:portable` | PASS：`攒股收息-0.1.0-portable-x64.exe`（约 86.6 MB） |
| `npm run smoke:app` | 本机不可运行（问题 2）；CI job 待验证 |

## 4. 已接受的设计代价（不计划修复）

- 长任务没有进度事件与取消（ADR-0001）；
- 上游抖动直接导致严格回测失败（ADR-0003）；
- Schema 1 不支持迁移（ADR-0002）；
- smoke 需人工联网执行，不进入每次 CI；
- 前端页面文件仍偏大（`TradesPage.tsx` 944 行、`SettingsPage.tsx` 641 行）；
- 数据适配器与 Research 的 Python 实现有意重复（三域隔离约束）；
- `:root` 之外仍有 125 处、111 种页面级装饰色：已登记并用基线门禁阻止继续漂移，
  不追求为一次性颜色命名 token。
