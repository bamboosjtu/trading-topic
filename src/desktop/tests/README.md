# 测试分层

测试与产品源码同域，运行时不读取或执行 `labs/`、`research/`。各层由
`vitest.config.mts` 的 projects 显式编组；`tests/` 目录只存放验收向量（fixture）与
说明，不存放测试文件。

| 层 | 实际包含 | 职责 | 是否进入 `npm test` |
| --- | --- | --- | --- |
| unit | `electron/domain/**`、`electron/ipc/**`、`electron/services/**/*.unit.test.ts`、`shared/**`、`renderer/src/**/*.test.{ts,tsx}`、`scripts/**/*.test.mjs` | 纯计算、领域规则、入口安全/信封、通道覆盖、门禁脚本、格式化与展示模型 | 是 |
| contract | `electron/data/**/*.test.ts`（排除 `*.smoke.test.ts`） | 外部响应解析、来源切换、错误与完整性契约；网络应 mock | 是 |
| integration | `electron/services/**/*.test.ts`（排除 `*.unit.test.ts`）、`electron/storage/**`、`electron/export/**` | SQLite、事务、服务编排、备份恢复与工作簿 | 是 |
| smoke | `electron/data/**/*.smoke.test.ts` | 受控真实联网验证与证据落盘 | 否，需 `RUN_MARKET_SMOKE=1` 单独运行 |

常用命令：

```powershell
npm test              # unit + contract + integration
npm run test:coverage # 同上并输出覆盖率；不达标即失败
npm run test:unit
npm run test:contract
npm run test:integration
npm run smoke:market-data   # 真实联网，写入 artifacts/market-data-smoke.json
npm run smoke:app           # 真实 Electron 启动冒烟（需图形会话，先 build）
node scripts/pack-portable.mjs --smoke  # Windows 下打包、解压 ZIP 并启动 EXE，先 build
```

## 覆盖率门禁

`vitest.config.mts` 的 coverage 只统计**逻辑层**：`electron/{domain,data,services,
storage,ipc}`、`shared`、渲染侧的 `api` / `_shared` / `backtest` 纯模型；页面组件与
主进程入口不计入，避免用百分数掩盖没有测试的 UI。

阈值：lines 78% / statements 78% / functions 80% / branches 74%（当前约 80.6% /
76.9% / 82.8% / 80.6%）。降低阈值需要在本文件说明原因。

## 覆盖缺口（有意保留）

- `electron/main.ts`、`electron/preload.ts`、`backupRestoreWorker.ts` 没有直接单测：
  IPC 入口安全、信封与通道覆盖由 `electron/ipc/*.test.ts` 用假 ipcMain 覆盖，
  真实 Electron 启动由 `npm run smoke:app` 覆盖；
- 页面组件只测了错误边界与防抖 Hook，没有交互级 UI 测试；
- 数据源 smoke 依赖网络，不进入每次 CI。

## 测试选择原则

- 纯规则优先在 unit 层形成最小输入/输出断言；
- contract 层只验证应用声明的数据源契约，不验证第三方实现细节；
- integration 层覆盖跨模块边界和事务，不重复穷举 unit 层分支；
- 金额与金融口径同时覆盖边界值（零碎股、跨月顺延、同日多事件、跨年）；
- 日期相关测试使用固定时钟（`vi.setSystemTime`）或由官方交易日历推导，不让断言
  随自然日或节假日过期；
- 不在测试里复制生产逻辑作为期望值（例如 ETF 代码前缀、XIRR 公式），否则实现
  改变时测试会跟着一起错。

## smoke 证据格式

`artifacts/market-data-smoke.json`：

- `observed`：本次真实联网结果（目录、行情、公司行动、停复牌、健康检查、落库）；
- `simulated`：受控故障演练（故意让腾讯失败 + 固定时钟），**不是**本次真实结果；
- `status`：`passed` / `failed`；失败同样写盘并保留 `error.message`，便于审计；
- 最近一次成功基线需在发布说明中注明日期，不能默认沿用旧 artifact。
