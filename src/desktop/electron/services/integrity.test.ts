import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { BACKTEST_CALIBER_VERSION } from "../../shared/constants";
import type { BackupPayload, LedgerEntry, MarketDataCacheEntry } from "../../shared/contracts";
import { validateBackup } from "../domain/backupValidation";
import { buildCoverageImpairments } from "../domain/dailyAttribution";
import { reduceLedger } from "../domain/ledgerReducer";
import { LocalDatabase } from "../storage/database";
import { AppService } from "./appService";
import { missingLivePriceRanges } from "./livePriceSync";

const symbol = "601398";
const buy: LedgerEntry = {
  id: "buy", type: "buy", symbol, securityType: "stock", businessDate: "2026-07-01",
  price: 10, quantity: 100, recordedAt: "2026-07-01T01:00:00Z", currency: "CNY", source: "user",
};
function prices(days: string[]): MarketDataCacheEntry {
  return {
    symbol, dividends: [], prices: days.map((date) => ({ date, close: 10 })),
    provenance: {
      adjustment: "none", source: "tencent", primarySource: "tencent", fallbackUsed: false,
      dataCutoff: days.at(-1)!, fetchedAt: "2026-07-09T08:00:00Z", caliberVersion: BACKTEST_CALIBER_VERSION,
    },
  };
}

describe("实盘与备份边界", () => {
  let db: LocalDatabase;
  let service: AppService;
  beforeEach(async () => {
    db = await LocalDatabase.open(":memory:");
    service = new AppService(db);
  });
  afterEach(() => db.close());
  const validate = (data: BackupPayload) =>
    validateBackup(data, db.getSchemaVersion(), db.getSchemaFingerprint());

  it("改选草稿标的后可备份恢复，拒绝无效引用或外部备份中的错配", () => {
    const state = {
      request: { symbols: ["600036"], startDate: "2026-07-01", endDate: "2026-07-08",
        buyDay: 1, monthlyAmount: 3000 },
      chartMetric: "kline" as const, candlePeriod: "day" as const, chartSymbol: symbol,
      updatedAt: buy.recordedAt,
    };
    service.saveBacktestWorkspace(state);
    db.restoreBackup(validate(db.exportBackup()));
    expect(db.getBacktestWorkspace()?.chartSymbol).toBe("600036");
    expect(() => service.saveBacktestWorkspace({ ...state, activeExperimentId: "gone" })).toThrow("实验引用");
    expect(() => validate({ ...db.exportBackup(), backtestWorkspace: state })).toThrow("工作区");
  });

  it.each([true, false])("修正保留同日买卖顺序并能恢复，有底仓=%s", (hasBase) => {
    if (hasBase) db.addLedger({ ...buy, id: "base", price: 5, businessDate: "2026-06-30" });
    db.addLedger(buy);
    db.addLedger({ ...buy, id: "sell", type: "sell", price: 12, recordedAt: "2026-07-01T02:00:00Z" });
    const corrected = service.correctLedger(buy.id, { ...buy, fee: 1 });
    service.correctLedger(corrected.id, { ...buy, fee: 1, note: "复核" });
    db.restoreBackup(validate(db.exportBackup()));
    const pos = reduceLedger(db.listLedger(), buy.businessDate).positions.get(symbol);
    expect(pos?.cost).toBe(hasBase ? 750.5 : 0);
    expect(pos?.realizedPnl).toBe(hasBase ? 449.5 : 199);
  });

  it("多日缺口经恢复仍可按持仓过滤，局部补价不得丢失区间外的行情", () => {
    const days = ["2026-07-01", "2026-07-06", "2026-07-07", "2026-07-08"];
    const missingDates = ["2026-07-02", "2026-07-03"];
    db.saveLiveMarketPriceSnapshots([{
      ...prices(days), resultStatus: "partial",
      issues: [{ type: "gap", severity: "error", message: "缺价", classification: "cross_provider_common_gap",
        date: missingDates[0], endDate: missingDates[1], missingDates }],
    }]);
    db.restoreBackup(validate(db.exportBackup()));
    const request = { symbol, startDate: days[1], endDate: days[2] };
    const impairments = buildCoverageImpairments(
      db.listLiveMarketCoverage(), new Set([symbol]),
      new Map([[symbol, [{ startDate: missingDates[1], endDate: days[3] }]]]), days[0], days[3],
    );
    expect([...impairments[0].impairedDates]).toEqual([missingDates[1]]);
    expect(missingLivePriceRanges(db, [request])).toEqual([{ symbol, startDate: days[0], endDate: days[3] }]);
    expect(() => db.saveLiveMarketPriceSnapshots([prices(days.slice(1, 3))])).toThrow("完整区间");
    expect(db.listLiveMarketDates()).toEqual(days);
    db.saveLiveMarketPriceSnapshots([prices([...days, ...missingDates].sort())]);
    expect(missingLivePriceRanges(db, [request])).toEqual([]);
    expect(validate(db.exportBackup()).liveMarketPrices).toHaveLength(6);
  });

  it.each(["prices", "coverage", "both", "orphan"])("恢复前拒绝复权或悬空实盘数据 %s", (mode) => {
    db.saveLiveMarketPriceSnapshots([prices([buy.businessDate])]);
    const backup = db.exportBackup();
    if (mode === "prices" || mode === "both") backup.liveMarketPrices[0].adjustment = "qfq";
    if (mode === "coverage" || mode === "both") backup.liveMarketCoverage[0].adjustment = "qfq";
    if (mode === "orphan") backup.liveMarketPrices[0].coverage_id++;
    expect(() => validate(backup)).toThrow("覆盖");
  });

  it("恢复前校验交易日、未来日期、停牌证据和主键", () => {
    const backup = db.exportBackup();
    for (const businessDate of ["2099-01-05", "2026-07-04", "2026-10-01"]) {
      expect(() => validate({ ...backup, ledgerEntries: [{ ...buy, businessDate }] })).toThrow();
    }
    const event = { symbol, startDate: "2026-07-02", endDate: "2026-07-06",
      source: "公告", reason: "suspension" as const, fetchedAt: buy.recordedAt };
    expect(() => validate({ ...backup, tradingInterruptions: [event] })).not.toThrow();
    for (const rows of [[event, event], [{ ...event, source: "" }], [{ ...event, fetchedAt: "invalid" }],
      [{ ...event, endDate: "2026-07-01" }]]) {
      expect(() => validate({ ...backup, tradingInterruptions: rows })).toThrow();
    }
    expect(() => validateBackup({ ...backup, tradingInterruptions: undefined },
      db.getSchemaVersion(), db.getSchemaFingerprint())).toThrow();
  });
});
