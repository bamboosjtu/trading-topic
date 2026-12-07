# 2026-12-07 架构、代码质量与文档质量评审

> **代码基线**：`main` @ `0de67a1`（本轮修复后）
> **评审日期**：2026-12-07
> **范围**：`src/desktop` 全部生产代码（22,374 行 / 77 文件）、文档与质量门禁。
> **方法**：通读源码与文档 + 本地执行门禁 + 针对门禁本身的取证；联网 smoke 未执行。

## 1. 本轮结果

本轮评审提出的 **36 项问题（1 P0 / 9 P1 / 26 P2）已全部关闭**，按"只保留仍存在"
的归档要求，已关闭项不再逐一列出；逐条修复对应关系见提交 `5cda198..0de67a1`
（门禁、IPC 契约、用例服务拆分、领域单次遍历、存储与渲染修复、文档与 CI）。

修复主线：

- 域隔离门禁在 Windows 上恢复实际扫描（此前静默扫描 0 个文件）；
- AppService 拆为六个用例服务，实盘行情补齐收敛为单一实现；
- IPC 通道常量化、入口运行时校验、错误码信封，UI 不再把瞬时故障当数据不存在；
- 删除 108 处评审轮次标签、统一行尾，引入 ESLint/Prettier 与 Windows CI；
- 架构、README、数据源与测试说明与代码对齐，新增评审归档、ADR、RUNBOOK 与许可文件。

## 2. 未关闭问题

| # | 严重度 | 问题 | 现状 | 关闭条件 |
| --- | --- | --- | --- | --- |
| 1 | P1 | 构建与打包门禁未闭环 | 本机 `npm run build` 在 renderer 阶段报 esbuild 临时文件 `Access is denied`（三次复现）；`pack:portable` 未执行；CI 已配置但运行结果未核验 | CI 或干净环境 build 通过，或定位为环境问题并记录规避方案，且完成一次打包 |
| 2 | P1 | 联网 smoke 未重跑 | 证据仍是 2026-08-09 旧格式；失败落盘的新逻辑未经过真实运行 | `smoke:market-data` 产生 `status=passed` 与 `observed` 段，并在发布说明记录时间 |
| 3 | P2 | 装饰色未 token 化 | `index.css` 在 `:root` 之外仍有 194 处 / 131 种十六进制色 | 按 DESIGN_SYSTEM 登记规则逐步收敛；不阻断发布 |
| 4 | P2 | 发布物第三方许可未核验 | 尚无便携产物，无法确认 Electron/Chromium 许可文件随包 | 打包后解包检查并记录 |
| 5 | P2 | 2027 官方日历未发布 | `2027.json` 为 `pending_official_schedule`，跨年构建被有意阻断 | 公告发布后录入并跑日历门禁 |
| 6 | P2 | 主进程入口无直接测试 | `main.ts`/`preload.ts`/`backupRestoreWorker.ts` 无单测；无覆盖率阈值 | 增加入口级测试，或以 CI 构建 + 人工冒烟替代并记录 |
| 7 | P2 | 端到端走查与外部对账未做 | 未启动应用做交互/可访问性检查；未与成交单或公告对账 | 完成一次走查清单与至少一个标的的对账 |

## 3. 验证结果

| 命令 | 结果 |
| --- | --- |
| `npm run typecheck` | PASS |
| `npm run lint` | PASS（0 error） |
| `npm test` | PASS：25 个文件 / 304 项 |
| `npm run check:domain-boundaries` | PASS，扫描 125 个文件 |
| `npm run check:market-calendar` | PASS（2026 official；2027 pending） |
| `npm run build` | FAIL（问题 1） |
| `npm run smoke:market-data` | 未执行（问题 2） |
| `npm run pack:portable` | 未执行（问题 1、4） |

## 4. 已接受的设计代价（不计划修复）

- 长任务没有进度事件与取消（ADR-0001）；
- 上游抖动直接导致严格回测失败（ADR-0003）；
- Schema 1 不支持迁移（ADR-0002）；
- smoke 需人工联网执行，不进入每次 CI；
- 前端页面文件仍偏大（`TradesPage.tsx` 944 行、`SettingsPage.tsx` 641 行）；
- 数据适配器与 Research 的 Python 实现有意重复（三域隔离约束）。
