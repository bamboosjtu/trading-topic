# 发布与故障处置手册

> 适用：`src/desktop`（R1）。命令均在 `src/desktop` 下执行。

## 1. 发布前检查

```powershell
git status --short          # 确认没有未提交改动
npm ci                      # 干净安装（release 脚本也会执行）
npm run check:market-calendar
npm run check:domain-boundaries
npm run typecheck
npm run lint
npm test
npm run build
npm run smoke:market-data   # 真实联网；失败也写 artifacts
```

必须全部通过才允许打包。注意：

- `check:domain-boundaries` 必须打印扫描文件数（当前约 108 个）；只打印"通过"而没有
  文件数属于异常；
- `check:market-calendar` 要求**当前年度**为 `official`；跨年后先补年度 JSON，
  不得用 `pending_official_schedule` 发布；
- `smoke:market-data` 需要网络，百度/东财可能返回 403/429：失败时看
  `artifacts/market-data-smoke.json` 的 `status=failed` 与 `error.message`，
  记录失败原因后再决定是否重试，**不要删除失败记录**；
- 发布说明中写明本次 smoke 的 `executedAt` 与通过的检查项数量。

## 2. 打包与产物

```powershell
npm run pack:portable
```

- 产物目录：`release/portable-build-<时间戳>-<进程号>/`，目录名唯一，避免覆盖或
  写入正在运行的旧 `app.asar`；
- 可执行文件名：`攒股收息-<版本>-portable-x64.exe`（`package.json` 的
  `build.artifactName`）；
- 打包使用的 Electron 发行版来自 `node_modules/electron/dist`（`electronDist`），
  不要混用全局 Electron；
- 发布记录保留：版本号、提交号、smoke 证据时间、产物目录与文件大小。

完整链路：`npm run release`。

## 3. 回滚

1. 保留上一版本便携 EXE 与对应 `package.json` 版本号，回滚 = 重新分发旧 EXE；
2. **数据库不回滚**：Schema 1 指纹固定，新旧版本都能打开同一库；若新版本改了结构，
   改动本身已违反 ADR-0002，必须停止发布而不是写迁移；
3. 用户数据异常时，优先让用户导出 JSON 备份并保留 `userData` 目录原件，不要删除；
4. 回滚后确认启动、历史实验可读、备份导出可用三项即可恢复使用。

## 4. 故障处置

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

- 现象：弹窗"攒股收息无法启动"，随后退出。
- 取证：`%APPDATA%/攒股收息/crash.log`（开发模式为 `src/desktop/.userData/crash.log`）；
- 常见原因：数据库指纹不匹配（旧版本或手工改过的库）、目录无写权限、磁盘满；
- 处置：保留原 `stock-income.sqlite` 不动，另起新数据目录验证；确认是旧库后，
  让用户导出旧备份再新建库，**不要删除原文件**。

### 4.6 备份恢复失败

- 现象：恢复前校验报错（引用图、字段、行情覆盖、目录 provenance 等）。
- 处置：备份文件保持原样；用文本编辑器抽查对应字段；校验失败时现有数据库不会
  被修改；恢复前系统已生成 `pre-restore-<时间戳>.json` 安全备份。

## 5. 依赖升级

- 升级 Electron / better-sqlite3：必须执行 `npm run rebuild`，并回归打包后启动、
  数据库读写、备份恢复；
- 升级 Ant Design：`index.css` 中有集中式样式覆盖（允许 `!important`），逐页回归
  表格、Modal、日期选择器；
- 升级 ECharts：回归回测 K 线、收益率与回撤三个图表的渲染与按需加载块大小。
