# 攒股收息桌面端架构

> 更新日期：2026-12-07
>
> 适用范围：`src/desktop`（R1）。需求口径见 [PRD_R1.md](PRD_R1.md)，数据源细节见
> [`src/desktop/docs/数据源.md`](../../src/desktop/docs/数据源.md)，发布与故障处置见
> [RUNBOOK.md](RUNBOOK.md)。

## 0. 范围、非目标与验收

**范围**

- 单机、单端、本地优先的 Electron 桌面应用：历史回测（沪深京 A 股 + 境内交易所 ETF）、
  手工实盘事实记录、持仓估值、收益日历、JSON 备份恢复与 XLSX 导出；
- 领域计算、数据获取、SQLite 事务、备份校验全部在 Node.js（主进程）完成；
- 渲染进程只负责展示与表单，不持有 Node、文件系统或数据库能力。

**非目标**

- 不连接券商、不下单、不导入对账单；
- 不启动 Python / 本地 HTTP 端口，不读取 Labs 或 Research 的数据目录与运行环境；
- 不做组合回测、再平衡、滚动窗口或费用模型切换；
- 不迁移旧数据库、不兼容旧备份（当前唯一基线为 Schema 1）。

**验收基线**

- `npm run typecheck`、`npm run lint`、`npm run test:coverage`、`npm run build` 全部通过；
- 测试覆盖率阈值（逻辑层）：lines/statements 78%、functions 80%、branches 74%；
- 域隔离门禁扫描文件数 > 0 且无 `labs/`、`research/` 引用；
- CSS 颜色漂移门禁通过（新增硬编码颜色需登记）；
- 当前年度交易日历为 `official`，且最大回测区间内年度齐全；
- 打包内容门禁通过：Electron/Chromium 许可、asar 入口与原生模块解包；
- 渲染进程不直接访问文件、SQLite 与网络；
- 所有对外数据结果携带来源、截止日与完整性状态（`complete / confirmed_non_trading / incomplete`）。

## 1. 三域隔离

Labs、Research、Src 是三个独立生命周期的域。共享的是经过评审的结论、口径和验收
向量，不是源码或运行环境。

- Labs 负责探索；
- Research 负责可复现地形成证据；
- Src 依据评审结论独立实现产品行为；
- 跨域验证使用带来源提交、截止日、口径版本和预期结果的最小复制向量；
- 目标域测试必须驱动本域实现，禁止在测试时导入、执行或读取另一个域。

三个域各自存在相似的回测算法或数据适配器是隔离带来的有意重复，不构成"应抽取共享
核心"的代码异味。该约束由 `scripts/check-domain-boundaries.mjs` 在 `pretest` 与
`prebuild` 中强制执行（脚本自身有单测，且在 Windows 上使用 `fileURLToPath` 计算根
目录，不允许再退回 `new URL(...).pathname`）。

## 2. 进程与安全边界

```text
React Renderer（展示/表单）
      ↓  受限 preload API（仅 DesktopApi 方法）
Electron IPC（36 个白名单通道 + 信封）
      ↓
Node.js 用例服务（catalog / backtest / live / ledger / dividend / evidence）
      ↓
domain（纯计算） + data（外部适配器） + storage（SQLite）
```

### 2.1 Renderer

- 负责表单、表格、图表、状态与错误展示，不实现金融公式；
- `marketChartModel.ts` 只做前复权日 OHLCV 的周/月聚合、均线等展示转换；收益率与
  回撤序列直接消费领域层返回值；
- 图表使用 `loading / ready / unavailable / error` 判别联合，不以空数组同时表达多种状态；
- 不直接读取文件、SQLite 或网络凭据，不使用任意 IPC channel；
- `RouteErrorBoundary` 兜底单页渲染异常，避免整窗白屏。

### 2.2 Preload

- 在 `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true` 下运行；
- 只暴露 `DesktopBridge` 中声明的业务方法，不暴露 `ipcRenderer`、`fs`、`shell` 或通用调用入口；
- 通道名来自 `shared/ipcChannels.ts`，main 与 preload 共用一份注册表。

### 2.3 Electron main

- 管理窗口与应用生命周期；
- 注册白名单 IPC handler，统一校验调用来源、入口参数与错误信封；
- 执行领域计算、数据获取、SQLite 事务、备份恢复与日志导出；
- 对外部链接只允许 http/https 由系统浏览器打开；
- 崩溃与未捕获异常写入 `userData/crash.log`，数据库可用时同步写运行日志。

### 2.4 错误契约

每个 IPC handler 返回 `{ ok: true, value } | { ok: false, error: { code, message } }`。
渲染侧 `renderer/src/api/client.ts` 解包为带 `code` 的 `ApiError`：

| code | 含义 | UI 处理 |
| --- | --- | --- |
| `VALIDATION` | 入口参数或业务规则不合法 | 提示具体字段问题 |
| `NOT_FOUND` | 引用的实验/流水/候选项不存在 | 清除失效引用 |
| `CONFLICT` | 状态冲突（如重复确认分红） | 提示刷新后重试 |
| `DATA_QUALITY` | 行情/公司行动未通过完整性门禁 | 展示原因，不重试自动修复 |
| `UPSTREAM` | 外部数据源失败 | 允许重试 |
| `INTERNAL` | 未分类异常 | 记录日志并提示 |

## 3. 代码目录

```text
src/desktop/
├── electron/
│   ├── data/                 # 产品自有数据源适配器与健康检查
│   ├── domain/               # 回测、账本归约、持仓估值、归因、XIRR、回撤、备份校验
│   ├── export/               # XLSX 等本地导出
│   ├── services/             # 用例服务（组合根 appService + 六个用例）
│   ├── storage/              # SQLite schema、仓储与事务
│   ├── main.ts
│   └── preload.ts
├── renderer/                 # React 工作台
│   └── src/pages/            # 回测与三个实盘页面；_shared/ 为复用 Hook
├── shared/                   # 进程间契约、IPC 通道与入口校验
├── tests/fixtures/           # 产品自有验收向量
├── scripts/                  # 构建/发布/门禁脚本
└── package.json
```

用例服务职责：

| 服务 | 职责 |
| --- | --- |
| `catalogService` | 证券目录刷新、完整性门禁、本地快照回退 |
| `backtestService` | 回测请求校验、行情获取、指标计算、实验持久化 |
| `liveService` | 持仓估值、实盘行情刷新、收益日历 |
| `livePriceSync` | 实盘行情补齐的单一实现（缺失区间 → 取数 → 判定 → 原子写入） |
| `ledgerService` | 流水查询、录入、追加式修正与冲正 |
| `dividendService` | 待确认分红发现、确认与忽略 |
| `evidenceService` | 证券级停复牌证据获取与手工维护 |
| `appService` | 组合根：装配依赖并转发，不承载业务规则 |

## 4. 数据来源

产品依据 Lab 01 已评审结论独立实现适配器，入口在 `electron/data/`。当前固定的
主备关系与严格门禁以 [`数据源.md`](../../src/desktop/docs/数据源.md) 为准，摘要：

| 数据 | 产品主源 | 校验源或备用源 |
| --- | --- | --- |
| 沪深京 A 股目录 | 上交所、深交所、北交所公开列表合并 | 三地全部成功才原子替换；失败回退上次完整快照 |
| 境内 ETF 目录 | 新浪基金行情中心 | 沪深交易所官方 ETF 列表校验、补全与整段备用 |
| 不复权日线 | 腾讯 `newfqkline` | 新浪不复权日线整段备用 |
| 前复权 OHLCV | 腾讯 qfq | 新浪短日线或全量 KLC + 独立前复权因子（仅图表） |
| 股票公司行动 | 东方财富 `RPT_SHAREBONUS_DET` | 同花顺 F10；巨潮公告提供已评审差异化分红校准向量 |
| 股票配股 | 东方财富 `RPT_IPO_ALLOTMENT` | 同花顺 F10；只报告不参与 |
| ETF 现金分红 | 新浪累计分红因子 | 东方财富基金 F10 校验、补漏与整段备用 |
| 股票停复牌 | 东方财富 `RPT_STOCKCALENDAR`（`EVENT_TYPE_CODE=023`） | 百度股市通 / QuantSource 逐日披露备用；人工公告补证 |
| ETF 停牌 | 东方财富基金公告列表 `JJGG` + 公告正文 | 无结构化备用；人工公告补证 |
| 年度交易日历 | 应用内置上交所年度休市安排 | 当前年度非 `official` 时发布构建失败 |

- 代码表由产品自有 Node.js 适配器直接请求交易所公开接口，不执行 Python 或 AkShare；
- ETF 目录以沪深交易所官方合并集合为最终成员集合，新浪只覆盖名称；官方失败时拒绝刷新；
- 多标的按顺序获取，腾讯/新浪/东财之间按业务语义切换，不做按日期拼接；
- 停复牌证据是独立事实维度：用于解释"交易所开市但该证券停牌"的合法缺口，不把停牌
  伪装成行情缺失；自动获取失败时保留旧证据。

## 5. 本地数据库与文件

使用 `better-sqlite3` 在 Electron 主进程直接读写 `app.getPath("userData")/stock-income.sqlite`。
Windows 便携版从 `process.execPath` 定位解压后的 EXE，将 `userData` 和 `sessionData` 指向同级 `data/`。开发模式沿用项目内的 `.userData/`。

- R1 唯一数据库基线为 Schema 1，并写入固定 schema fingerprint 与 DDL 形状指纹；
  只允许创建空的新库或打开版本、表集合和指纹全部匹配的当前库。旧版本、同版本旧结构、
  缺表或指纹不匹配均保持原文件不变并阻止启动；不迁移、不自动删除；
- 备份契约与 Schema 1 的当前发布 fingerprint 同步。`validateBackup()` 在覆盖事务前
  依次验证账本 ID/数值/引用图、事实类型专属字段、`reduceLedger()` 完整性、关联买入对来源分红的引用、
  回测试验与结果、行情价格与覆盖、公司行动、证券目录 provenance 与工作区引用；
- 恢复时 worker 分块读取并校验 JSON，主进程随后以同一 JSON 写入器原子保存当前库的安全备份。同一数据目录使用单实例锁。导出在一个读事务内完成。写入安全备份后取得 SQLite 写锁，在同一事务内检查本连接变更计数及其他连接的提交版本，发生写入即中止覆盖。
- `app_logs` 只保留最近 5,000 条，仅用于诊断；
- 持仓、流水与收益日历 XLSX 均在主进程生成，渲染进程不接触文件路径与文件系统。

## 6. 行情尾部与消费边界

价格和 K 线适配器共享 `MarketFetchResult<T>`：`rows`、`requestedThrough`、`dataCutoff`、
`tailStatus`、`issues`、`provenance` 均不可省略。

- 严格回测的不复权价格只接受 `complete` 或独立交易日历确认的 `confirmed_non_trading`；
  `incomplete` 在领域计算和 SQLite 写入前终止。仅前复权失败时实验仍可保存，图表记录错误或缺失原因；
- 实盘查看：可暂存两源中 `dataCutoff` 更新的不完整结果，但页面状态为 `partial`，
  覆盖只记录到实际截止日，下一次继续补齐尾部；
- 法定休市：由年度 official 日历证明；双源空响应本身不是证据；
- 个股停牌：必须有证券级明确证据才能沿用前收盘估值并标记估值状态。停复牌证据
  由 `evidenceService` 维护（东方财富逐证券历史事件主源、百度 / QuantSource 独立备用、ETF 走基金公告），
  人工公告证据与自动证据分离且自动同步不删除；
- 实盘行情写入、覆盖记录及备份恢复只接受不复权价格。局部刷新若遇到未完成覆盖，扩大到完整相交区间再补价。重试失败保留原价格和逐日缺口。
- 停牌证据能解释无报价日。实际回测区间内的公司行动遇到无报价日时，停止计算并指出事件日期，避免静默丢失分红或送转。
- 修正交易且业务日未变时沿用原成交位置。登记日持股变动会更新待确认分红估算，提交时复核窗口所见数量。已确认金额保留在原始流水中。

## 7. 收益归因状态

实盘领域通过 `projectInvestmentCash` 按业务日投影有效流水。买入含费支出全额记负现金流，卖出净收入和现金分红到账记正现金流。关联买入保留来源分红引用供审计，两笔事实分别进入现金流。期末 XIRR 资产取估值截止日持仓市值。日度资本基数由期初持仓市值与当日全部买入支出构成。

若任一买入、卖出或分红晚于估值截止日，事实类累计指标继续重算，正式市值、投资总收益、
XIRR、期间收益和对应日度归因统一进入 `null / partial`。该状态不单独持久化，修正或
冲正后始终可审计地重算。

## 8. 日历生命周期与诊断

年度日历文件显式区分 `official` 与 `pending_official_schedule`。`prebuild` 和测试要求
构建当年为 official；运行时不以日历缺失阻断数据库打开或窗口创建。主界面显示当前年度
告警。行情 Provider 允许长历史区间内部缺少年度日历，但要求请求结束日期所在年度为
official；缺失时在联网前以明确的尾部日历原因阻断。

设置页与 `AppDiagnostics` 暴露年度状态与当前年度休市日，渲染层日期选择器与后端使用
同一份休市日集合，避免"界面可选、提交被拒"。官方安排发布后更新年度 JSON 是发布维护项。
应用不提供含义混杂的全局数据截止日，各页面展示自己的实验截止、估值截止或目录更新时间。

## 9. 界面风格

- 使用冷白画布、深墨蓝信息层级与亮蓝单一动作色；
- Tailwind、Ant Design 与手写 CSS 共用同一套冷蓝语义 token：`index.css` 的 `:root`
  定义跨组件颜色变量，业务样式通过 `var(--color-*)` 引用；页面级装饰色需在
  [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) 登记；
- 每个 Tab 的详细设计见 [desktop_ui/](desktop_ui/)。
