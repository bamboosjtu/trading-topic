/**
 * IPC 通道注册表。
 *
 * main 与 preload 都从这里取值：通道名不再是两处各写一遍的裸字符串，
 * 漏注册或拼错会在类型检查阶段暴露，而不是运行时抛 "No handler registered"。
 */
export const IPC_CHANNELS = {
  appHealth: "app:health",
  diagnostics: "diagnostics:get",
  dataSources: "data-sources:check",
  backtestRun: "backtest:run",
  stocks: "stocks:list",
  etfs: "etfs:list",
  backtestExperiments: "backtest:experiments:list",
  backtestExperiment: "backtest:experiment:get",
  backtestExperimentDelete: "backtest:experiment:delete",
  backtestDetail: "backtest:detail",
  backtestWorkspace: "backtest:workspace:get",
  backtestWorkspaceSave: "backtest:workspace:save",
  backtestExperimentExport: "backtest:experiment:export",
  positionsOverview: "positions:overview",
  positionsRefresh: "positions:refresh",
  positionsExport: "positions:export",
  ledgerQuery: "ledger:query",
  ledgerExport: "ledger:export",
  incomeCalendar: "income-calendar:get",
  incomeCalendarExport: "income-calendar:export",
  ledgerPreview: "ledger:preview",
  ledgerAdd: "ledger:add",
  ledgerRecord: "ledger:record:get",
  ledgerCorrect: "ledger:correct",
  ledgerReverse: "ledger:reverse",
  settings: "settings:get",
  backupExport: "backup:export",
  backupRestore: "backup:restore",
  logsExport: "logs:export",
  dividendsDiscover: "dividends:discover",
  dividendsList: "dividends:list",
  dividendsConfirm: "dividends:confirm",
  dividendsIgnore: "dividends:ignore",
  interruptionsList: "interruptions:list",
  interruptionsAdd: "interruptions:add",
  interruptionsDelete: "interruptions:delete",
} as const;

export type IpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];

/** 通道名 → handler 返回值的原始类型由 DesktopApi 约束，这里只做联合校验。 */
export const IPC_CHANNEL_VALUES: readonly IpcChannel[] = Object.freeze(
  Object.values(IPC_CHANNELS),
);
