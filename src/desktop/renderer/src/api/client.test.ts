import { afterEach, describe, expect, it, vi } from "vitest";
import { AppError } from "../../../shared/apiError";
import type { DesktopApi, LedgerEntryInput } from "../../../shared/contracts";
import { api } from "./client";

const request = {
  symbols: ["601398"], startDate: "2026-07-01", endDate: "2026-07-24", monthlyAmount: 3000, buyDay: 1,
};
const entry: LedgerEntryInput = {
  type: "buy", businessDate: "2026-07-01", symbol: "601398", securityType: "stock", quantity: 100, price: 5,
};
const calendar = { month: "2026-07", scope: "all" } as const;
const interruption = {
  symbol: "601398", startDate: "2026-07-02", endDate: "2026-07-03", reason: "suspension",
} as const;
const ledger = { page: 1, pageSize: 20, symbol: "601398" } as const;
const inputs = {
  health: [], checkDataSources: [], listAStocks: [], listEtfs: [], runBacktest: [request],
  listBacktestExperiments: [], getBacktestExperiment: ["e"], deleteBacktestExperiment: ["e"],
  getBacktestDetail: ["r"], getBacktestWorkspace: [],
  saveBacktestWorkspace: [{
    request, chartMetric: "return", candlePeriod: "day", chartSymbol: "601398",
    updatedAt: "2026-07-24T01:00:00Z",
  }],
  exportBacktestExperiment: ["e"], getPositionsOverview: [], refreshPositionsMarket: [], exportPositions: [],
  queryLedger: [ledger], exportLedger: [ledger], getIncomeCalendar: [calendar], exportIncomeCalendar: [calendar],
  previewLedger: [entry, "s1"], addLedger: [entry], getLedgerRecord: ["s1"], correctLedger: ["s1", entry],
  reverseLedger: ["s1", "修正"], getSettings: [], getDiagnostics: [], exportBackup: [],
  restoreBackup: [], exportLogs: [], discoverPendingDividends: [], listPendingDividends: [],
  confirmPendingDividend: ["p", { expectedHoldingQuantity: 100, actualAmount: 9.5 }],
  ignorePendingDividend: ["p"], listTradingInterruptions: ["601398"],
  addTradingInterruption: [{ ...interruption, source: "公告" }], deleteTradingInterruption: [interruption],
} satisfies { [K in keyof DesktopApi]: Parameters<DesktopApi[K]> };

describe("渲染端与 preload 的接口契约", () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each(Object.keys(inputs) as (keyof DesktopApi)[])("%s 调用同名方法，保留参数顺序并解包", async (key) => {
    const method = vi.fn().mockResolvedValue({ ok: true, value: key });
    vi.stubGlobal("window", { desktop: { [key]: method } });
    await expect(Reflect.apply(api[key], api, inputs[key])).resolves.toBe(key);
    expect(method).toHaveBeenCalledExactlyOnceWith(...inputs[key]);
  });

  it("分红候选变更保留冲突类型及提示", async () => {
    const error = { code: "CONFLICT", message: "登记日持股已变化" };
    vi.stubGlobal("window", { desktop: { confirmPendingDividend: async () => ({ ok: false, error }) } });
    const pending = api.confirmPendingDividend("p", { expectedHoldingQuantity: 100 });
    await expect(pending).rejects.toBeInstanceOf(AppError);
    await expect(pending).rejects.toMatchObject(error);
  });

  it("纯浏览器中没有桌面服务时明确报错", () => {
    vi.stubGlobal("window", {});
    expect(() => api.getBacktestWorkspace()).toThrow("桌面服务不可用");
  });
});
