import type {
  IncomeCalendarQuery,
  LedgerQuery,
  SecurityType,
} from "../../../shared/contracts";

/**
 * TanStack Query 键的唯一来源。
 *
 * 同一个目录此前在不同页面用了 `["stocks"]` 与 `["instruments","stock"]`
 * 两套键，导致重复请求与失效不一致；所有页面改为从本文件取键。
 * `*Root` 是前缀键，用于跨筛选条件失效整组查询。
 */
export const queryKeys = {
  health: ["health"] as const,
  settings: ["settings"] as const,
  diagnostics: ["diagnostics"] as const,
  dataSourceHealth: ["data-source-health"] as const,
  instruments: (securityType: SecurityType) =>
    ["instruments", securityType] as const,
  backtestExperiments: ["backtest:experiments"] as const,
  backtestExperiment: (experimentId?: string) =>
    ["backtest:experiment", experimentId] as const,
  backtestDetail: (resultId?: string) => ["backtest:detail", resultId] as const,
  backtestWorkspace: ["backtest:workspace"] as const,
  positions: ["positions:overview"] as const,
  incomeCalendar: (query: IncomeCalendarQuery) =>
    ["income-calendar", query] as const,
  incomeCalendarRoot: ["income-calendar"] as const,
  ledger: (query: LedgerQuery) => ["ledger:query", query] as const,
  ledgerRoot: ["ledger:query"] as const,
  pendingDividends: ["pending-dividends"] as const,
  tradingInterruptions: ["trading-interruptions"] as const,
} as const;
