import type { TradeDateContext } from "../domain/marketCalendar";
import type { LocalDatabase } from "../storage/database";

/** 构造交易日判定上下文：已知交易日取自本地实盘行情。 */
export function tradeDateContextFor(
  database: LocalDatabase,
  symbol?: string,
): TradeDateContext | undefined {
  if (!symbol) return undefined;
  return {
    knownTradingDates: database
      .listLiveMarketPrices([symbol])
      .map((row) => row.date),
  };
}
