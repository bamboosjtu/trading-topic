import { app, BrowserWindow, dialog, ipcMain, shell } from "electron";
import { existsSync, mkdirSync, appendFileSync } from "node:fs";
import { readFile, stat, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Worker } from "node:worker_threads";
import type {
  BacktestRequest,
  BacktestWorkspaceState,
  ConfirmPendingDividendInput,
  IncomeCalendarQuery,
  LedgerEntryInput,
  LedgerQuery,
  ValidatedBackupPayload,
} from "../shared/contracts";
import { IPC_CHANNELS } from "../shared/ipcChannels";
import { createSecureHandle } from "./ipc/secureHandle";
import { isTrustedAppUrl } from "./ipc/trustedUrl";
import {
  assertBacktestRequestInput,
  assertBacktestWorkspaceState,
  assertConfirmPendingDividendInput,
  assertDeleteInterruptionInput,
  assertIdentifier,
  assertIncomeCalendarQuery,
  assertLedgerEntryInput,
  assertLedgerQuery,
  assertOptionalSymbol,
  assertReversalReason,
  assertTradingInterruptionInput,
} from "../shared/ipcValidation";
import { buildBacktestWorkbook } from "./export/backtestWorkbook";
import {
  buildIncomeCalendarWorkbook,
  buildLedgerWorkbook,
  buildPositionsWorkbook,
} from "./export/liveWorkbooks";
import { AppService } from "./services/appService";
import { LocalDatabase } from "./storage/database";

const __dirname = fileURLToPath(new URL(".", import.meta.url));
const PROJECT_ROOT = app.isPackaged ? process.resourcesPath : process.cwd();
const DEV_USER_DATA_DIR = resolve(PROJECT_ROOT, ".userData");
// 备份恢复文件大小上限降到 64 MiB，更符合 R1 阶段数据量。
// JSON 解析和领域校验在 worker 线程完成，避免冻结主进程。
const BACKUP_RESTORE_MAX_BYTES = 64 * 1024 * 1024;

if (!app.isPackaged) app.setPath("userData", DEV_USER_DATA_DIR);
if (!existsSync(app.getPath("userData"))) {
  mkdirSync(app.getPath("userData"), { recursive: true });
}

let database: LocalDatabase;
let service: AppService;

/**
 * 应用启动冒烟：构建 out/ 后由 scripts/run-app-smoke.mjs 拉起真实 Electron，
 * 通过 renderer 的 `window.desktop` 调用 health/diagnostics，验证
 * preload → IPC → 主进程 → SQLite 的完整链路，而不是只测单个函数。
 */
const APP_SMOKE = process.env["DESKTOP_APP_SMOKE"] === "1";

// 导出/备份文件名时间戳统一使用北京时间，与界面显示保持一致。
function timestamp(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date());
  const value = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((part) => part.type === type)?.value ?? "";
  return `${value("year")}-${value("month")}-${value("day")}-${value("hour")}-${value("minute")}-${value("second")}`;
}

function createWindow(): BrowserWindow {
  const preloadPath = join(__dirname, "..", "preload", "preload.js");
  const win = new BrowserWindow({
    width: 1920,
    height: 1080,
    minWidth: 1280,
    minHeight: 720,
    backgroundColor: "#f6f8fb",
    title: "攒股收息",
    show: !APP_SMOKE,
    autoHideMenuBar: true,
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    // 仅允许 http/https 在外部浏览器打开，避免 file://、javascript:、
    // 自定义协议等被 shell.openExternal 转交给系统处理而引入风险。
    try {
      const parsed = new URL(url);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        void shell.openExternal(parsed.href);
      }
    } catch {
      // 非法 URL 直接忽略，不抛出到主进程。
    }
    return { action: "deny" };
  });

  // 拦截当前窗口导航。桌面应用为 SPA，不允许窗口内导航到外部页面，
  // 避免 preload 向被注入的远程页面暴露 window.desktop。
  win.webContents.on("will-navigate", (event, url) => {
    if (!isTrustedAppUrl(url, trustedUrlOptions())) event.preventDefault();
  });

  const devUrl = process.env["ELECTRON_RENDERER_URL"];
  if (devUrl) void win.loadURL(devUrl);
  else void win.loadFile(join(__dirname, "..", "renderer", "index.html"));
  return win;
}

/**
 * 应用启动冒烟：等页面加载完成后，从 renderer 侧调用两个只读接口，
 * 验证 preload 注入、IPC 来源校验、信封解包与 SQLite 打开都是通的。
 */
async function runAppSmoke(win: BrowserWindow): Promise<void> {
  let finished = false;
  const finish = (code: number, message: string): void => {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    process.stdout.write(
      code === 0 ? `APP_SMOKE_OK ${message}\n` : `APP_SMOKE_FAIL ${message}\n`,
    );
    database?.close();
    app.exit(code);
  };
  const timer = setTimeout(() => finish(1, "超时：30 秒内未完成启动检查"), 30_000);
  try {
    if (win.webContents.isLoading()) {
      await new Promise<void>((resolve, reject) => {
        win.webContents.once("did-finish-load", () => resolve());
        win.webContents.once(
          "did-fail-load",
          (_event, code, description) =>
            reject(new Error(`页面加载失败 ${code} ${description}`)),
        );
      });
    }
    const health = (await win.webContents.executeJavaScript(
      "window.desktop.health()",
    )) as { ok?: boolean; value?: { status?: string; version?: string } };
    if (!health?.ok || health.value?.status !== "ok") {
      throw new Error(`health 信封异常：${JSON.stringify(health)}`);
    }
    const diagnostics = (await win.webContents.executeJavaScript(
      "window.desktop.getDiagnostics()",
    )) as { ok?: boolean; value?: { schemaVersion?: number } };
    if (!diagnostics?.ok || typeof diagnostics.value?.schemaVersion !== "number") {
      throw new Error(`diagnostics 不可用：${JSON.stringify(diagnostics)}`);
    }
    finish(
      0,
      `version=${health.value.version ?? "unknown"} schema=${diagnostics.value.schemaVersion}`,
    );
  } catch (error) {
    finish(1, error instanceof Error ? error.message : String(error));
  }
}

/** 可信页面判定参数：开发模式用 dev URL，打包模式精确匹配 renderer/index.html。 */
function trustedUrlOptions(): { devUrl?: string; rendererIndexPath: string } {
  return {
    devUrl: process.env["ELECTRON_RENDERER_URL"],
    rendererIndexPath: join(__dirname, "..", "renderer", "index.html"),
  };
}

/**
 * 校验 IPC 消息来源，拒绝不可信页面或子 Frame 调用特权接口。
 */
function assertTrustedSender(event: Electron.IpcMainInvokeEvent): void {
  if (
    event.senderFrame !== event.sender.mainFrame ||
    !isTrustedAppUrl(event.senderFrame?.url ?? "", trustedUrlOptions())
  ) {
    throw new Error("拒绝不可信页面调用");
  }
}

function registerIpc(): void {
  const secureHandle = createSecureHandle({
    ipcMain,
    assertSender: assertTrustedSender,
  });

  secureHandle(IPC_CHANNELS.appHealth, () => {
    return {
      status: "ok",
      version: app.getVersion(),
      storage: "sqlite",
    };
  });
  secureHandle(IPC_CHANNELS.diagnostics, () => service.getDiagnostics());
  secureHandle(IPC_CHANNELS.dataSources, () => service.checkDataSources());
  secureHandle(IPC_CHANNELS.backtestRun, (_event, request: BacktestRequest) =>
    service.runBacktest(assertBacktestRequestInput(request)),
  );
  secureHandle(IPC_CHANNELS.stocks, () => service.listAStocks());
  secureHandle(IPC_CHANNELS.etfs, () => service.listEtfs());
  secureHandle(IPC_CHANNELS.backtestExperiments, () =>
    service.listBacktestExperiments(),
  );
  secureHandle(
    IPC_CHANNELS.backtestExperiment,
    (_event, experimentId: string) =>
      service.getBacktestExperiment(assertIdentifier(experimentId, "实验 ID")),
  );
  secureHandle(
    IPC_CHANNELS.backtestExperimentDelete,
    (_event, experimentId: string) =>
      service.deleteBacktestExperiment(
        assertIdentifier(experimentId, "实验 ID"),
      ),
  );
  secureHandle(IPC_CHANNELS.backtestDetail, (_event, backtestId: string) =>
    service.getBacktestDetail(assertIdentifier(backtestId, "回测 ID")),
  );
  secureHandle(IPC_CHANNELS.backtestWorkspace, () =>
    service.getBacktestWorkspace(),
  );
  secureHandle(
    IPC_CHANNELS.backtestWorkspaceSave,
    (_event, state: BacktestWorkspaceState) =>
      service.saveBacktestWorkspace(assertBacktestWorkspaceState(state)),
  );
  secureHandle(
    IPC_CHANNELS.backtestExperimentExport,
    async (_event, experimentId: string) => {
      const experiment = service.getBacktestExperiment(experimentId);
      const result = await dialog.showSaveDialog({
        title: "导出回测试验",
        defaultPath: `攒股收息-回测试验-${timestamp()}.xlsx`,
        filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }],
      });
      if (result.canceled || !result.filePath) return { cancelled: true };
      await writeFile(
        result.filePath,
        await buildBacktestWorkbook(experiment),
      );
      database.log(
        "info",
        `已导出回测试验 ${experiment.experimentId} 的 ${experiment.results.length} 条结果及明细`,
      );
      return { cancelled: false, path: result.filePath };
    },
  );
  secureHandle(IPC_CHANNELS.positionsOverview, () => service.getPositionsOverview());
  secureHandle(IPC_CHANNELS.positionsRefresh, () => service.refreshPositionsMarket());
  secureHandle(IPC_CHANNELS.positionsExport, async () => {
    const overview = service.getPositionsOverview();
    const result = await dialog.showSaveDialog({
      title: "导出持仓明细",
      defaultPath: `攒股收息-持仓明细-${timestamp()}.xlsx`,
      filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }],
    });
    if (result.canceled || !result.filePath) return { cancelled: true };
    await writeFile(result.filePath, await buildPositionsWorkbook(overview));
    database.log("info", "已导出持仓明细");
    return { cancelled: false, path: result.filePath };
  });
  secureHandle(IPC_CHANNELS.ledgerQuery, (_event, query: LedgerQuery) =>
    service.queryLedger(assertLedgerQuery(query)),
  );
  secureHandle(IPC_CHANNELS.ledgerRecord, (_event, entryId: string) =>
    service.getLedgerRecord(assertIdentifier(entryId, "流水 ID")),
  );
  secureHandle(IPC_CHANNELS.ledgerExport, async (_event, query: LedgerQuery) => {
    const exportResult = service.exportLedger({
      ...assertLedgerQuery(query),
      page: 1,
      pageSize: 100,
    });
    const result = await dialog.showSaveDialog({
      title: "导出交易流水",
      defaultPath: `攒股收息-交易流水-${timestamp()}.xlsx`,
      filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }],
    });
    if (result.canceled || !result.filePath) return { cancelled: true };
    await writeFile(
      result.filePath,
      await buildLedgerWorkbook(exportResult),
    );
    database.log("info", `已导出 ${exportResult.rows.length} 条交易流水`);
    return { cancelled: false, path: result.filePath };
  });
  secureHandle(
    IPC_CHANNELS.incomeCalendar,
    (_event, query: IncomeCalendarQuery) =>
      service.getIncomeCalendar(assertIncomeCalendarQuery(query)),
  );
  secureHandle(
    IPC_CHANNELS.incomeCalendarExport,
    async (_event, query: IncomeCalendarQuery) => {
      const canonicalQuery = assertIncomeCalendarQuery(query);
      const view = await service.getIncomeCalendar(canonicalQuery);
      const result = await dialog.showSaveDialog({
        title: "导出收益日历",
        defaultPath: `攒股收息-收益日历-${canonicalQuery.month}-${timestamp()}.xlsx`,
        filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }],
      });
      if (result.canceled || !result.filePath) return { cancelled: true };
      await writeFile(result.filePath, await buildIncomeCalendarWorkbook(view));
      database.log("info", `已导出 ${canonicalQuery.month} 收益日历`);
      return { cancelled: false, path: result.filePath };
    },
  );
  secureHandle(
    IPC_CHANNELS.ledgerPreview,
    (_event, input: LedgerEntryInput, replacingEntryId?: string) =>
      service.previewLedger(
        assertLedgerEntryInput(input),
        replacingEntryId === undefined
          ? undefined
          : assertIdentifier(replacingEntryId, "被替换流水 ID"),
      ),
  );
  secureHandle(IPC_CHANNELS.ledgerAdd, (_event, input: LedgerEntryInput) =>
    service.addLedger(assertLedgerEntryInput(input)),
  );
  secureHandle(
    IPC_CHANNELS.ledgerCorrect,
    (_event, entryId: string, input: LedgerEntryInput) =>
      service.correctLedger(
        assertIdentifier(entryId, "流水 ID"),
        assertLedgerEntryInput(input),
      ),
  );
  secureHandle(
    IPC_CHANNELS.ledgerReverse,
    (_event, entryId: string, reason: string) =>
      service.reverseLedger(
        assertIdentifier(entryId, "流水 ID"),
        assertReversalReason(reason),
      ),
  );
  secureHandle(IPC_CHANNELS.settings, () => service.getSettings());

  secureHandle(IPC_CHANNELS.dividendsDiscover, () => service.discoverPendingDividends());
  secureHandle(IPC_CHANNELS.dividendsList, () => service.listPendingDividends());
  secureHandle(
    IPC_CHANNELS.dividendsConfirm,
    (_event, id: string, input: ConfirmPendingDividendInput) =>
      service.confirmPendingDividend(
        assertIdentifier(id, "待确认分红 ID"),
        assertConfirmPendingDividendInput(input),
      ),
  );
  secureHandle(IPC_CHANNELS.dividendsIgnore, (_event, id: string) =>
    service.ignorePendingDividend(assertIdentifier(id, "待确认分红 ID")),
  );

  // 证券级停复牌证据管理（手工录入/列出/删除）。
  secureHandle(IPC_CHANNELS.interruptionsList, (_event, symbol?: string) =>
    service.listTradingInterruptions(assertOptionalSymbol(symbol)),
  );
  secureHandle(IPC_CHANNELS.interruptionsAdd, (_event, input) =>
    service.addTradingInterruption(assertTradingInterruptionInput(input)),
  );
  secureHandle(IPC_CHANNELS.interruptionsDelete, (_event, input) =>
    service.deleteTradingInterruption(assertDeleteInterruptionInput(input)),
  );

  secureHandle(IPC_CHANNELS.backupExport, async () => {
    const result = await dialog.showSaveDialog({
      title: "导出 JSON 备份",
      defaultPath: `攒股收息-backup-${timestamp()}.json`,
      filters: [{ name: "JSON", extensions: ["json"] }],
    });
    if (result.canceled || !result.filePath) return { cancelled: true };
    await writeFile(
      result.filePath,
      JSON.stringify(database.exportBackup(), null, 2),
      "utf8",
    );
    database.log("info", "已导出 JSON 备份");
    return { cancelled: false, path: result.filePath };
  });

  secureHandle(IPC_CHANNELS.backupRestore, async () => {
    const selected = await dialog.showOpenDialog({
      title: "选择 JSON 备份",
      properties: ["openFile"],
      filters: [{ name: "JSON", extensions: ["json"] }],
    });
    const filePath = selected.filePaths[0];
    if (selected.canceled || !filePath) return { cancelled: true };
    // 使用异步文件读取，避免冻结主进程。
    const fileStat = await stat(filePath);
    const fileSize = fileStat.size;
    if (fileSize > BACKUP_RESTORE_MAX_BYTES) {
      await dialog.showMessageBox({
        type: "error",
        title: "备份文件过大",
        message: `备份文件 ${fileSize.toLocaleString()} 字节超出 ${BACKUP_RESTORE_MAX_BYTES.toLocaleString()} 字节上限。`,
        detail: "请确认选择的是应用导出的 JSON 备份，而非其他大型文件。",
        buttons: ["关闭"],
        defaultId: 0,
      });
      return { cancelled: true };
    }
    const fileContent = await readFile(filePath, "utf8");
    const confirmation = await dialog.showMessageBox({
      type: "warning",
      title: "确认恢复",
      message: "恢复会覆盖当前流水和回测记录。",
      detail: "系统会先在本地生成安全备份。此操作不会读取 Labs 或 Research。",
      buttons: ["取消", "生成备份并恢复"],
      defaultId: 0,
      cancelId: 0,
    });
    if (confirmation.response !== 1) return { cancelled: true };
    const safetyBackupPath = join(
      app.getPath("userData"),
      `pre-restore-${timestamp()}.json`,
    );
    // 安全备份使用异步写入。
    await writeFile(
      safetyBackupPath,
      JSON.stringify(database.exportBackup(), null, 2),
      "utf8",
    );
    // JSON 解析和领域校验在 worker 线程完成，避免冻结主进程。
    // 校验失败时不会进入 restoreBackup，现有数据不被触碰。
    // 仓储门面（storage）单向复用 domain 的纯校验函数，domain 不依赖 storage。
    // 补充 exit 兜底和超时，避免 worker 异常退出但未触发 message/error
    // 时 Promise 永远悬挂。
    const schemaVersion = database.getSchemaVersion();
    const schemaFingerprint = database.getSchemaFingerprint();
    const backup = await new Promise<ValidatedBackupPayload>(
      (resolvePromise, rejectPromise) => {
        const worker = new Worker(
          join(__dirname, "backupRestoreWorker.js"),
          {
            workerData: { fileContent, schemaVersion, schemaFingerprint },
          },
        );
        let settled = false;
        // timer 先声明，cleanup 通过闭包引用，避免 TDZ。
        let timer: NodeJS.Timeout | null = null;
        const cleanup = (reason: "done" | "error" | "exit" | "timeout") => {
          if (settled) return;
          settled = true;
          if (timer) clearTimeout(timer);
          worker.removeAllListeners();
          if (reason !== "done") {
            worker.terminate().catch(() => {});
          }
        };
        timer = setTimeout(() => {
          cleanup("timeout");
          rejectPromise(new Error("备份校验超时（60 秒）"));
        }, 60_000);
        worker.on("message", (message: { success: boolean; data?: ValidatedBackupPayload; error?: string }) => {
          if (settled) return;
          if (message.success && message.data) {
            cleanup("done");
            worker.terminate().catch(() => {});
            resolvePromise(message.data);
          } else {
            cleanup("error");
            rejectPromise(new Error(message.error ?? "备份校验失败"));
          }
        });
        worker.on("error", (error) => {
          if (settled) return;
          cleanup("error");
          rejectPromise(error);
        });
        // worker 异常退出但未触发 message/error 时，通过 exit 兜底拒绝。
        worker.on("exit", (code) => {
          if (settled) return;
          cleanup("exit");
          rejectPromise(
            new Error(`备份校验 worker 异常退出（code=${code}）`),
          );
        });
      },
    );
    database.restoreBackup(backup);
    database.log("info", "已从 JSON 备份恢复");
    return {
      cancelled: false,
      restored: true,
      path: filePath,
      safetyBackupPath,
    };
  });

  secureHandle(IPC_CHANNELS.logsExport, async () => {
    const result = await dialog.showSaveDialog({
      title: "导出运行日志",
      defaultPath: `攒股收息-log-${timestamp()}.txt`,
      filters: [{ name: "Text", extensions: ["txt"] }],
    });
    if (result.canceled || !result.filePath) return { cancelled: true };
    await writeFile(result.filePath, database.getLogs(), "utf8");
    return { cancelled: false, path: result.filePath };
  });
}

app
  .whenReady()
  .then(async () => {
    const databasePath = join(app.getPath("userData"), "stock-income.sqlite");
    database = await LocalDatabase.open(databasePath);
    service = new AppService(database);
    registerIpc();
    database.log("info", "应用启动");
    const win = createWindow();
    if (APP_SMOKE) void runAppSmoke(win);
  })
  .catch((error) => {
    const message = error instanceof Error ? error.message : String(error);
    recordFatal("startup", error);
    dialog.showErrorBox(
      "攒股收息无法启动",
      `${message}\n\nMVP 不迁移或兼容旧数据库。请保留原文件，并使用新的本地数据目录启动当前版本。`,
    );
    app.quit();
  });

/** 崩溃/未处理异常落盘：数据库可能尚未打开，文件日志是唯一可靠通道。 */
function recordFatal(scope: string, error: unknown): void {
  const detail =
    error instanceof Error ? (error.stack ?? error.message) : String(error);
  try {
    appendFileSync(
      join(app.getPath("userData"), "crash.log"),
      `[${new Date().toISOString()}] ${scope}\n${detail}\n\n`,
      "utf8",
    );
  } catch {
    // 崩溃路径本身不再抛错，避免二次失败掩盖原始异常。
  }
  try {
    database?.log("error", `${scope}: ${detail}`.slice(0, 2_000));
  } catch {
    // 同上。
  }
}

process.on("uncaughtException", (error) => {
  recordFatal("uncaughtException", error);
  if (app.isReady()) {
    dialog.showErrorBox("攒股收息发生未处理错误", String(error?.message ?? error));
  }
  app.quit();
});

process.on("unhandledRejection", (reason) => {
  // 后台异步任务（行情刷新、备份校验）的拒绝不应静默消失，
  // 也不应让应用直接退出；记录后继续运行。
  recordFatal("unhandledRejection", reason);
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  database?.close();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});
