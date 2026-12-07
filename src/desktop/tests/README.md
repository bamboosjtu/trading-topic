# 测试分层

测试与产品源码同域，运行时不读取或执行 `labs/`、`research/`。各层由
`vitest.config.mts` 的 projects 显式编组；`tests/` 目录只存放验收向量（fixture）与
说明，不存放测试文件。

| 层 | 实际包含 | 职责 | 是否进入 `npm test` |
| --- | --- | --- | --- |
| unit | `electron/domain/**/*.test.ts`、`electron/services/**/*.unit.test.ts`、`shared/**/*.test.ts`、`renderer/src/**/*.test.{ts,tsx}`、`scripts/**/*.test.mjs` | 纯计算、领域规则、入口校验、门禁脚本、格式化与展示模型 | 是 |
| contract | `electron/data/**/*.test.ts`（排除 `*.smoke.test.ts`） | 外部响应解析、来源切换、错误与完整性契约；网络应 mock | 是 |
| integration | `electron/services/**/*.test.ts`（排除 `*.unit.test.ts`）、`electron/storage/**`、`electron/export/**` | SQLite、事务、服务编排、备份恢复与工作簿 | 是 |
| smoke | `electron/data/**/*.smoke.test.ts` | 受控真实联网验证与证据落盘 | 否，需 `RUN_MARKET_SMOKE=1` 单独运行 |

常用命令：

```powershell
npm test            # unit + contract + integration（25 个文件 / 304 项）
npm run test:unit
npm run test:contract
npm run test:integration
npm run smoke:market-data   # 真实联网，写入 artifacts/market-data-smoke.json
```

测试选择原则：

- 纯规则优先在 unit 层形成最小输入/输出断言；
- contract 层只验证应用声明的数据源契约，不验证第三方实现细节；
- integration 层覆盖跨模块边界和事务，不重复穷举 unit 层分支；
- 金额与金融口径同时覆盖边界值（零碎股、跨月顺延、同日多事件、跨年）；
- 日期相关测试使用固定时钟（`vi.setSystemTime`）或由官方交易日历推导，不让断言
  随自然日或节假日过期；
- 不在测试里复制生产逻辑作为期望值（例如 ETF 代码前缀、XIRR 公式），否则实现
  改变时测试会跟着一起错。

smoke 证据格式（`artifacts/market-data-smoke.json`）：

- `observed`：本次真实联网结果（目录、行情、公司行动、停复牌、健康检查、落库）；
- `simulated`：受控故障演练（故意让腾讯失败 + 固定时钟），**不是**本次真实结果；
- `status`：`passed` / `failed`；失败同样写盘并保留 `error.message`，便于审计；
- 最近一次成功基线需在发布说明中注明日期，不能默认沿用旧 artifact。

已知缺口（有意保留或待补）：

- `electron/main.ts`、`electron/preload.ts`、`backupRestoreWorker.ts` 没有直接单测；
  IPC 参数校验由 `shared/ipcValidation.test.ts` 覆盖，主进程入口靠代码评审；
- 渲染层只有纯模型测试（`marketChartModel`、`formatters`），没有组件级测试；
- 未配置覆盖率阈值：现阶段以关键不变量与门禁脚本回归为主，避免为数字而写测试。
