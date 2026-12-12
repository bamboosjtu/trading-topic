# 攒股收息 R1 桌面应用

纯 Node.js/TypeScript 的本地 Electron 应用：历史回测 + 手工实盘事实记录 + 持仓/收益分析。
产品范围见 [PRD_R1.md](../../docs/product/PRD_R1.md)，进程与隔离边界见
[ARCHITECTURE.md](../../docs/product/ARCHITECTURE.md)。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 桌面外壳 | Electron 35 + electron-vite |
| 前端 | React 18 + TypeScript + Ant Design + Tailwind CSS |
| 状态与请求 | TanStack Query |
| 图表 | ECharts |
| 本地服务 | Electron main + 受限 IPC（36 个白名单通道） |
| 数据库 | SQLite（better-sqlite3，WAL，持久化到 userData） |
| 测试 | Vitest（unit / contract / integration / smoke） |

## 工程文档

- [架构](../../docs/product/ARCHITECTURE.md)：进程边界、IPC 错误契约、用例服务与数据来源摘要；
- [PRD](../../docs/product/PRD_R1.md)：范围、金融口径、非目标与验收标准；
- [数据源](docs/数据源.md)：上游端点、主备关系、严格门禁、缓存与剩余风险；
- [测试分层](tests/README.md)：unit / contract / integration / smoke 的职责、命令与已知缺口；
- [发布与故障处置](../../docs/product/RUNBOOK.md)：发布、回滚、数据源故障与跨年日历；
- [评审归档](reviews/README.md)：按期存档的评审结论与未关闭风险；
- [第三方许可](THIRD_PARTY_NOTICES.md)：随包分发的第三方组件与许可；
- [设计系统](../../docs/product/DESIGN_SYSTEM.md)：颜色 token、版式与验收清单。

产品不 import、执行或读取 `labs/`、`research/`；该约束由
`npm run check:domain-boundaries` 在 `pretest` / `prebuild` 中强制，脚本自身有单测。

## 开发命令

从本目录运行：

```powershell
# 需要 Node.js 22 或更高版本
# 中国大陆网络如需 Electron 镜像，可在当前终端设置：
# $env:ELECTRON_MIRROR="https://npmmirror.com/mirrors/electron/"
npm install
npm run dev            # 启动 Electron（业务操作需要 preload 与 main 进程）
npm run typecheck      # tsc --noEmit
npm run lint           # ESLint（禁用 any / 未使用变量 / 产品代码 console）
npm test               # unit + contract + integration
npm run test:coverage  # 同上并输出覆盖率；逻辑层阈值 lines/statements 78%、functions 80%、branches 74%
npm run ci             # 与 push/PR 一致：类型检查、lint、带覆盖率的测试及生产构建
npm run build          # prebuild 校验日历、域隔离与颜色漂移后构建
npm run check:css-colors   # CSS 颜色漂移守卫（新增硬编码颜色会失败）
npm run format:check   # Prettier 检查（不阻断提交，可按需执行）
```

`npm run dev:renderer` 只适合检查纯前端渲染；该模式下没有 `window.desktop`，
业务查询会提示"桌面服务不可用"。

构建说明：renderer 使用 `target: "esnext"` + terser 压缩。Electron 35 自带 Chromium 134，
不需要为旧浏览器降级；这样可跳过 Vite 的 `vite:esbuild-transpile` 后处理。该步骤会把
>1MB 的产物写入系统临时目录，在 Windows 上偶发因文件占用导致 `remove ...: Access is denied`
而整次构建失败（本仓库曾连续复现三次）。

发布相关命令：

```powershell
# 打包内容门禁：只做 --dir 打包，检查可执行文件、Electron/Chromium 许可、
# asar 入口与 better-sqlite3 解包（不依赖 NSIS 下载，可进 CI）
npm run check:package

# 应用启动冒烟：真实 Electron 拉起构建产物，从 renderer 调用 health/diagnostics，
# 验证 preload → IPC → SQLite 全链路；需要图形会话
npm run smoke:app

# 发布前受控联网验证目录、行情、公司行动、停复牌主备源与来源落库；
# 成功或失败都会写入 artifacts/market-data-smoke.json（observed / simulated 两段）
npm run smoke:market-data

# 生成 release/portable-build-<批次>/攒股收息-<版本>-portable-x64.zip
npm run pack:portable

# 完整发布：安装项目依赖、检查、测试、构建、检查包内容、联网验证、解压并启动 ZIP 中的 EXE
npm run release
```

两个命令都在项目内生成一个 ZIP。在资源管理器中右键 ZIP，选择“全部解压”，目标选择普通完整性、可写的文件夹。打开解压后的文件夹，双击 `investment_research.exe`。账本和会话数据保存在同级 `data/`。同一目录只运行一个应用实例。搬迁时复制整个文件夹。升级前先退出应用并保留原有 `data/`，也可通过设置页导出、恢复当前版本的 JSON 备份。

Windows 上的 `dev`、`preview` 和 `smoke:app` 默认将项目依赖里的同版 Electron 复制到独立的系统临时目录，退出后清理副本。用户为开发或预览显式配置的 `ELECTRON_EXEC_PATH` 仍可使用。成品 ZIP 在新建的系统临时目录中解压验证。所有路径都保留沙箱，避免从项目目录继承低完整性标签。预览已有构建可运行 `npm run preview -- --skipBuild`，打包期间请勿并发重建 `out/`。

`npm run smoke:app` 使用项目里的 Electron 检查已有的 `out/`。`npm run release` 将成品 ZIP 解压到新建的测试目录，在原有的 `TEMP`、`TMP` 环境中直接启动 EXE，检查渲染器沙箱、IPC 和同级 SQLite 账本。失败时终端显示退出码，并保留 ZIP。[发布手册](../../docs/product/RUNBOOK.md)

构建门禁（`prebuild` / `pretest`）会检查：当前年度交易日历为 official、最大 15 年
区间年度齐全、产品代码没有跨域引用、CSS 没有新增未登记颜色。

桌面源码或工作流变更时，push 和 PR 会在 Windows 上运行 `desktop-ci`。本地使用 `npm ci` 后执行 `npm run ci` 可复验同一套检查。集成测试同时覆盖同一 SQLite 文件的两个连接，渲染侧测试确认保存后切页或恢复备份不会用缓存覆盖新状态。

需要分发 ZIP 时，在 GitHub **Actions → desktop-release → Run workflow** 选择分支并运行。工作流验证源码、构建、包内容及成品 ZIP 的实际启动，全部通过后可从本次运行的 **Artifacts** 下载 ZIP。真实行情验收在能访问交易所的本地环境运行 `npm run smoke:market-data`，本地 `npm run release` 也包含这项检查。

`.github/workflows/desktop-calendar-watch.yml` 每月检查年度日历，在北京时间 12 月额外检查次年是否已录入官方安排，
在跨年前暴露 2027 安排缺失。

## 能力摘要

细节与口径以 PRD 为准，这里只列边界：

- 沪深京 A 股与境内交易所 ETF 的目录检索，单次回测最多 10 个标的，支持混合比较；
- 每次运行创建不可变实验，保留历史、参数与导出 XLSX 明细；
- 固定金额月度投入、跨月顺延、零碎股、送转与现金分红回购；
- 严格行情门禁：双源尾部校验、共同缺口阻断、公司行动双源合并与冲突阻断；
- 实盘买入/卖出/分红录入，追加式修正与冲正，XIRR、回撤、收益日历归因；
- JSON 备份恢复（覆盖前完整校验）、脱敏日志导出、数据源健康检查；
- 不连接券商、不执行交易，仅供研究与记录。

## 数据与隐私

- 业务数据只保存在本机 SQLite；备份与日志由用户显式导出；
- 日志写入前脱敏（Bearer/Token/密码等模式），错误信息不回显密钥；
- 应用不监听本地 HTTP 端口，不包含账号体系或遥测。

## 已知限制

- 上游是未版本化的交易所与网页后端，接口或风控变化只会在下次请求暴露；发布前必须
  重跑 `npm run smoke:market-data`；
- 2027 年度休市安排发布前，跨年构建会被日历门禁阻断；
- 结论与历史遗留风险见 [reviews/](reviews/README.md)。
