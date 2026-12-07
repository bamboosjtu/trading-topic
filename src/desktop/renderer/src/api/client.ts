import { AppError, type ApiEnvelope } from "../../../shared/apiError";
import type {
  BacktestRequest,
  BacktestWorkspaceState,
  ConfirmPendingDividendInput,
  DesktopApi,
  DesktopBridge,
  IncomeCalendarQuery,
  LedgerEntryInput,
  LedgerQuery,
} from "../../../shared/contracts";

function bridge(): DesktopBridge {
  if (!window.desktop) {
    throw new Error("桌面服务不可用；请使用 npm run dev 启动 Electron");
  }
  return window.desktop;
}

/**
 * 解包主进程信封：成功返回业务值，失败抛带 `code` 的 ApiError。
 *
 * 错误码不能经由 contextBridge 传递（自定义 Error 子类会退化成普通 Error），
 * 所以信封在 renderer 侧解包，UI 继续用 try/catch，但可以按 code 区分处理。
 */
async function unwrap<T>(call: Promise<ApiEnvelope<T>>): Promise<T> {
  const envelope = await call;
  if (envelope.ok) return envelope.value;
  throw new AppError(envelope.error.code, envelope.error.message);
}

export const api: DesktopApi = {
  health: () => unwrap(bridge().health()),
  checkDataSources: () => unwrap(bridge().checkDataSources()),
  listAStocks: () => unwrap(bridge().listAStocks()),
  listEtfs: () => unwrap(bridge().listEtfs()),
  runBacktest: (request: BacktestRequest) =>
    unwrap(bridge().runBacktest(request)),
  listBacktestExperiments: () => unwrap(bridge().listBacktestExperiments()),
  getBacktestExperiment: (experimentId: string) =>
    unwrap(bridge().getBacktestExperiment(experimentId)),
  deleteBacktestExperiment: (experimentId: string) =>
    unwrap(bridge().deleteBacktestExperiment(experimentId)),
  getBacktestDetail: (backtestId: string) =>
    unwrap(bridge().getBacktestDetail(backtestId)),
  getBacktestWorkspace: () => unwrap(bridge().getBacktestWorkspace()),
  saveBacktestWorkspace: (state: BacktestWorkspaceState) =>
    unwrap(bridge().saveBacktestWorkspace(state)),
  exportBacktestExperiment: (experimentId: string) =>
    unwrap(bridge().exportBacktestExperiment(experimentId)),
  getPositionsOverview: () => unwrap(bridge().getPositionsOverview()),
  refreshPositionsMarket: () => unwrap(bridge().refreshPositionsMarket()),
  exportPositions: () => unwrap(bridge().exportPositions()),
  queryLedger: (query: LedgerQuery) => unwrap(bridge().queryLedger(query)),
  exportLedger: (query: LedgerQuery) => unwrap(bridge().exportLedger(query)),
  getIncomeCalendar: (query: IncomeCalendarQuery) =>
    unwrap(bridge().getIncomeCalendar(query)),
  exportIncomeCalendar: (query: IncomeCalendarQuery) =>
    unwrap(bridge().exportIncomeCalendar(query)),
  previewLedger: (input: LedgerEntryInput, replacingEntryId?: string) =>
    unwrap(bridge().previewLedger(input, replacingEntryId)),
  addLedger: (input: LedgerEntryInput) => unwrap(bridge().addLedger(input)),
  getLedgerRecord: (entryId: string) =>
    unwrap(bridge().getLedgerRecord(entryId)),
  correctLedger: (entryId: string, input: LedgerEntryInput) =>
    unwrap(bridge().correctLedger(entryId, input)),
  reverseLedger: (entryId: string, reason: string) =>
    unwrap(bridge().reverseLedger(entryId, reason)),
  getSettings: () => unwrap(bridge().getSettings()),
  getDiagnostics: () => unwrap(bridge().getDiagnostics()),
  exportBackup: () => unwrap(bridge().exportBackup()),
  restoreBackup: () => unwrap(bridge().restoreBackup()),
  exportLogs: () => unwrap(bridge().exportLogs()),
  discoverPendingDividends: () => unwrap(bridge().discoverPendingDividends()),
  listPendingDividends: () => unwrap(bridge().listPendingDividends()),
  confirmPendingDividend: (id: string, input: ConfirmPendingDividendInput) =>
    unwrap(bridge().confirmPendingDividend(id, input)),
  ignorePendingDividend: (id: string) =>
    unwrap(bridge().ignorePendingDividend(id)),
  listTradingInterruptions: (symbol?: string) =>
    unwrap(bridge().listTradingInterruptions(symbol)),
  addTradingInterruption: (
    input: Parameters<DesktopApi["addTradingInterruption"]>[0],
  ) => unwrap(bridge().addTradingInterruption(input)),
  deleteTradingInterruption: (
    input: Parameters<DesktopApi["deleteTradingInterruption"]>[0],
  ) => unwrap(bridge().deleteTradingInterruption(input)),
};

export type {
  AdjustedBar,
  BacktestExperiment,
  BacktestExperimentSummary,
  BacktestRequest,
  BacktestResult,
  BacktestCandlePeriod,
  BacktestChartMetric,
  BacktestWorkspaceState,
  ChartDataState,
  EntryType,
  DirectoryProvenance,
  DataSourceHealthItem,
  DataSourceHealthReport,
  DataSourceHealthStatus,
  ConfirmPendingDividendInput,
  IncomeCalendarQuery,
  IncomeCalendarScope,
  IncomeContribution,
  LedgerEntryInput,
  LedgerImpactPreview,
  LedgerQuery,
  LedgerRecordView,
  LiveDataQuality,
  MarketCalendarDiagnostic,
  PendingDividend,
  PendingDividendDiscoveryResult,
  PerformancePeriod,
  PositionView,
  SecurityTradingInterruption,
  SecurityTradingInterruptionView,
  SecurityType,
  SimpleBacktestRow,
  StockInfo,
  XirrStatus,
} from "../../../shared/contracts";
