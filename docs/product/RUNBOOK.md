# 发布与故障处置手册

> 适用：`src/desktop`（R1）。命令均在 `src/desktop` 下执行。

## 1. 发布前检查

```powershell
git status --short          # 确认没有未提交改动
npm ci                      # 干净安装（release 脚本也会执行）
npm run check:market-calendar
npm run check:domain-boundaries
npm run check:css-colors
npm run typecheck
npm run lint
npm run test:coverage
npm run build
npm run smoke:app           # 真实 Electron 启动冒烟（需要图形会话）
npm run check:package       # 打包内容 + 许可文件检查（--dir，不需要 NSIS）
npm run smoke:market-data   # 真实联网；失败也写 artifacts
```

完整发布以最终 EXE 的启动验证通过为准。各检查项的排查入口如下。

- `check:domain-boundaries` 必须打印扫描文件数（当前约 135 个）；只打印"通过"而
  没有文件数属于异常；
- `check:css-colors` 失败表示新增了未登记的硬编码颜色：复用 `--color-*` token，
  或按 DESIGN_SYSTEM 登记后运行 `npm run check:css-colors -- --update`；
- `check:market-calendar` 要求**当前年度**为 `official`；跨年后先补年度 JSON，
  不得用 `pending_official_schedule` 发布；每月 1 日的 `desktop-calendar-watch`
  工作流会提前暴露缺失；
- `smoke:app` 使用项目里的 Electron 检查构建产物。若进程在进入应用主进程前以 `0x80000003` 退出，按下文“启动失败”核对 Windows 窗口站错误；
- `smoke:market-data` 需要网络，百度/东财可能返回 403/429：失败时看
  `artifacts/market-data-smoke.json` 的 `status=failed` 与 `error.message`，
  记录失败原因后再决定是否重试，**不要删除失败记录**；
- 发布说明中写明本次 smoke 的 `executedAt` 与通过的检查项数量。

## 2. 打包与产物

```powershell
npm run check:package   # --dir 打包并检查内容/许可
npm run pack:portable
```

- `npm run pack:portable` 在项目 `release/portable-build-<批次>/` 生成 `攒股收息-<版本>-portable-x64.zip`。`npm run release` 还会解压这个 ZIP 并启动其中的 EXE。联网结果写入项目的 `artifacts/market-data-smoke.json`。
- 在资源管理器对 ZIP 选择“全部解压”，在解压后的可写文件夹双击 `investment_research.exe`。保留同目录的 DLL、`resources/` 和 `locales/`。第一次运行会创建 `data/`，存放 SQLite 和会话文件。迁移时复制整个文件夹。升级前先退出应用，保留原有 `data/` 或用旧版设置页导出 JSON 备份。
- `check:package` 会校验：可执行文件、`LICENSE.electron.txt`、
  `LICENSES.chromium.html`、`app.asar` 内的 main/preload/renderer 入口与
  `THIRD_PARTY_NOTICES.md`、`better-sqlite3` 原生模块已解包；
- 首次打包或升级 electron-builder 时可能需要下载 7zip / winCodeSign。网络
  TLS 不稳定会让 `pack:portable` 失败；已下载的工具会缓存，重试通常可继续；
  发布时核对终端打印的 ZIP 路径和解压后的启动结果；
- 构建 renderer 使用 `target: esnext` + terser：跳过 Vite 的
  `vite:esbuild-transpile` 后处理，避免其在 Windows 上把 >1MB 产物写入临时目录后
  因文件占用导致整次构建失败；
- 发布记录保留：版本号、提交号、smoke 证据时间、产物目录与文件大小。

本地完整发布使用 `npm run release`，其中包含真实行情联网检查。

## 3. CI 门禁

| 工作流 | 触发和验收 |
| --- | --- |
| `desktop-ci` | 桌面源码或对应工作流变更时由 push / PR 触发。在 Windows 上执行 `npm ci`、`npm run ci`，覆盖类型检查、lint、unit / contract / integration、覆盖率，以及带日历、域隔离和颜色检查的生产构建。 |
| `desktop-release` | 在 Actions 页面选择 **desktop-release → Run workflow** 和待发布分支。工作流依次安装锁定依赖、运行 `npm run ci`、检查包内容、制作并启动成品 ZIP。全部通过后，验证过的 ZIP 会出现在本次运行的 **Artifacts**。 |

便携包冒烟通过 Node.js 直接读取含中文的 ZIP 路径，解压到含中文和空格的目录，启动 `investment_research.exe` 并检查沙箱、IPC 和同级账本。下载的 ZIP 只需“全部解压”一次。

交易所可能拒绝 GitHub 托管 runner 的请求。真实行情验收在可访问数据源的本地网络执行 `npm run smoke:market-data`，结果写入 `artifacts/market-data-smoke.json`。GitHub 发布仍运行模拟数据源响应的契约测试。

`.github/workflows/desktop-calendar-watch.yml` 每月 1 日运行日历检查。北京时间 12 月启用 `--watch-next-year` 的监控会在次年文件缺失或仍为 pending 时返回失败。普通构建继续核验当前年度及历史覆盖。维护者应在交易所公布安排后录入并重跑监控。

## 4. 回滚

1. 保留上一版本便携 ZIP 与对应 `package.json` 版本号，回滚时重新分发该归档；
2. **数据库不回滚**：Schema 1 指纹固定，新旧版本都能打开同一库；若新版本改了结构，
   改动本身已违反 ADR-0002，必须停止发布而不是写迁移；
3. 用户数据异常时，优先让用户导出 JSON 备份并保留 `userData` 目录原件，不要删除；
4. 回滚后确认启动、历史实验可读、备份导出可用三项即可恢复使用。

## 5. 故障处置

### 4.1 数据源 403 / 429 / 结构变化

- 现象：设置页健康检查某项 `unavailable`；回测提示"数据源健康门禁未通过"；
  smoke `status=failed`。
- 处置：记录 URL、状态码、时间与 `error.message`；确认是否全局限流（换时间重试）还是
  字段/路径变化（对比 `electron/data/` 下解析器与响应样本）；修复前不发布。
- 用户侧：已缓存目录与行情仍可读；严格回测会明确失败，不会给出降级结果。

### 4.2 行情尾部不完整 / 双源共同缺口

- 现象：回测提示"严格回测行情尾部不完整"或"两源共同缺口"。
- 处置：先看 `issues` 是否落在请求区间；确认是否为个股停牌（需证券级证据）或交易所
  休市（需年度 official 日历）；不要在代码里把 `incomplete` 改成 `complete`。

### 4.3 公司行动冲突

- 现象："同日金额/送转比例/登记日冲突"。
- 处置：回到东方财富、同花顺与巨潮公告三方核对；若是差异化分红，只有命中已评审
  公告向量才允许校准；未知冲突保持阻断。

### 4.4 跨年缺少官方交易日历

- 现象：`npm run build` 失败并提示当前年度尚未更新；应用内显示年度告警，
  联网补齐与新回测被阻断，历史浏览与备份仍可用。
- 处置：从上交所公告页录入新年度 JSON（含 `source`、`closures` 区间），
  运行 `npm run check:market-calendar` 确认，再发布。

### 4.5 启动失败

若构建已输出 `built`，随后 `smoke:app` 失败，先查看冒烟退出码及主进程结果。已复现的一种 Windows 原因是工作区继承 Low 强制完整性标签，使 Electron 创建 Chromium 沙箱窗口站时收到 Win32 错误 5，进程以 `0x80000003` 退出。可用 `icacls node_modules\electron\dist\electron.exe` 检查标签，并结合崩溃栈确认具体原因。[Windows 完整性级别与进程创建](https://learn.microsoft.com/en-us/windows/win32/secauthz/mandatory-integrity-control#process-creation) · [Chromium 134 窗口站初始化](https://github.com/chromium/chromium/blob/134.0.6998.205/sandbox/policy/sandbox.cc#L54-L66)

旧版自解压 EXE 提示 “NSIS Error / Error writing temporary file” 时，启动器正在尝试写临时文件，应用还没有启动。使用本版 ZIP，在可写目录“全部解压”后打开 `investment_research.exe`，即可省去每次启动时的自解压步骤。

Windows 启动检查使用系统临时目录的独立副本，开发检查只复制 Electron 运行时，成品检查解压整个 ZIP。若目标目录本身带有 Low 标签，应将 ZIP 解压到普通用户的可写目录。请保留 Chromium 沙箱和既有系统权限。

发布冒烟沿用 Windows 原有的临时目录环境，在全新解压目录中启动应用，并核验沙箱内的渲染器经 preload 和 IPC 取到的健康状态、SQLite schema 版本及同级账本文件。解压后的进程仍受所在目录的完整性级别约束。Vite 的 500 kB 分块提示属于构建警告。

- 现象：弹窗"攒股收息无法启动"，随后退出。
- 便携版的应用崩溃记录在 EXE 同级的 `data/crash.log`，开发模式记录在 `src/desktop/.userData/crash.log`。主进程启动前退出时查看冒烟输出的原生退出码。
- 常见原因：数据库指纹不匹配（旧版本或手工改过的库）、目录无写权限、磁盘满；
- 处置：保留原 `stock-income.sqlite` 不动，另起新数据目录验证；确认是旧库后，
  让用户导出旧备份再新建库，**不要删除原文件**。

### 4.6 备份恢复失败

同一账本只允许一个实例。写安全备份期间若有本连接或其他连接写入，取得写锁后会终止本次覆盖。请确认写入已经完成再重试。工作区异常可在“历史回测”选择“重置工作区”，该操作不删除历史实验和账本。

- 现象：恢复前校验报错（引用图、字段、行情覆盖、目录 provenance 等）。
- 处置：备份文件保持原样；用文本编辑器抽查对应字段；校验失败时现有数据库不会
  被修改；恢复前系统已生成 `pre-restore-<时间戳>.json` 安全备份。

## 6. 依赖升级

- 升级 Electron / better-sqlite3：必须执行 `npm run rebuild`，并回归打包后启动、
  数据库读写、备份恢复；
- 升级 Ant Design：`index.css` 中有集中式样式覆盖（允许 `!important`），逐页回归
  表格、Modal、日期选择器；
- 升级 ECharts：回归回测 K 线、收益率与回撤三个图表的渲染与按需加载块大小。
