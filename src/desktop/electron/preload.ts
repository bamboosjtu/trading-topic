import { contextBridge, ipcRenderer } from "electron";
import type {
  BacktestRequest,
  BacktestWorkspaceState,
  ConfirmPendingDividendInput,
  DesktopBridge,
  IncomeCalendarQuery,
  LedgerEntryInput,
  LedgerQuery,
} from "../shared/contracts";
import { IPC_CHANNELS } from "../shared/ipcChannels";

/**
 * preload 只做通道转发，不判断业务结果。
 *
 * 每个方法返回主进程的 `ApiEnvelope`；解包与错误码由 renderer 侧的 api client
 * 完成。这样错误码不需要跨越 contextBridge（自定义 Error 子类在桥接时会丢失
 * 除 message 以外的字段）。
 */
const bridge: DesktopBridge = {
  health: () => ipcRenderer.invoke(IPC_CHANNELS.appHealth),
  checkDataSources: () => ipcRenderer.invoke(IPC_CHANNELS.dataSources),
  listAStocks: () => ipcRenderer.invoke(IPC_CHANNELS.stocks),
  listEtfs: () => ipcRenderer.invoke(IPC_CHANNELS.etfs),
  runBacktest: (request: BacktestRequest) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestRun, request),
  listBacktestExperiments: () =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestExperiments),
  getBacktestExperiment: (experimentId: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestExperiment, experimentId),
  deleteBacktestExperiment: (experimentId: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestExperimentDelete, experimentId),
  getBacktestDetail: (backtestId: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestDetail, backtestId),
  getBacktestWorkspace: () => ipcRenderer.invoke(IPC_CHANNELS.backtestWorkspace),
  saveBacktestWorkspace: (state: BacktestWorkspaceState) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestWorkspaceSave, state),
  exportBacktestExperiment: (experimentId: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.backtestExperimentExport, experimentId),
  getPositionsOverview: () => ipcRenderer.invoke(IPC_CHANNELS.positionsOverview),
  refreshPositionsMarket: () => ipcRenderer.invoke(IPC_CHANNELS.positionsRefresh),
  exportPositions: () => ipcRenderer.invoke(IPC_CHANNELS.positionsExport),
  queryLedger: (query: LedgerQuery) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerQuery, query),
  exportLedger: (query: LedgerQuery) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerExport, query),
  getIncomeCalendar: (query: IncomeCalendarQuery) =>
    ipcRenderer.invoke(IPC_CHANNELS.incomeCalendar, query),
  exportIncomeCalendar: (query: IncomeCalendarQuery) =>
    ipcRenderer.invoke(IPC_CHANNELS.incomeCalendarExport, query),
  previewLedger: (input: LedgerEntryInput, replacingEntryId?: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerPreview, input, replacingEntryId),
  addLedger: (input: LedgerEntryInput) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerAdd, input),
  getLedgerRecord: (entryId: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerRecord, entryId),
  correctLedger: (entryId: string, input: LedgerEntryInput) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerCorrect, entryId, input),
  reverseLedger: (entryId: string, reason: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.ledgerReverse, entryId, reason),
  getSettings: () => ipcRenderer.invoke(IPC_CHANNELS.settings),
  getDiagnostics: () => ipcRenderer.invoke(IPC_CHANNELS.diagnostics),
  exportBackup: () => ipcRenderer.invoke(IPC_CHANNELS.backupExport),
  restoreBackup: () => ipcRenderer.invoke(IPC_CHANNELS.backupRestore),
  exportLogs: () => ipcRenderer.invoke(IPC_CHANNELS.logsExport),
  discoverPendingDividends: () =>
    ipcRenderer.invoke(IPC_CHANNELS.dividendsDiscover),
  listPendingDividends: () => ipcRenderer.invoke(IPC_CHANNELS.dividendsList),
  confirmPendingDividend: (id: string, input: ConfirmPendingDividendInput) =>
    ipcRenderer.invoke(IPC_CHANNELS.dividendsConfirm, id, input),
  ignorePendingDividend: (id: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.dividendsIgnore, id),
  listTradingInterruptions: (symbol?: string) =>
    ipcRenderer.invoke(IPC_CHANNELS.interruptionsList, symbol),
  addTradingInterruption: (input) =>
    ipcRenderer.invoke(IPC_CHANNELS.interruptionsAdd, input),
  deleteTradingInterruption: (input) =>
    ipcRenderer.invoke(IPC_CHANNELS.interruptionsDelete, input),
};

contextBridge.exposeInMainWorld("desktop", bridge);
if (process.env["DESKTOP_APP_SMOKE"] === "1") {
  contextBridge.exposeInMainWorld("desktopSmoke", { rendererSandboxed: process.sandboxed === true });
}
