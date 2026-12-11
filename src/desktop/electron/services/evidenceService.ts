import type {
  SecurityTradingInterruption,
  SecurityTradingInterruptionView,
} from "../../shared/contracts";
import {
  AUTOMATIC_SUSPEND_SOURCES,
  EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE,
  fetchEastmoneyFundAnnouncementSuspensions,
  fetchTradingSuspensions,
  isEtfSymbol,
} from "../data/tradingSuspensions";
import type { LocalDatabase } from "../storage/database";
import type { CatalogService } from "./catalogService";

/**
 * 证券级停复牌证据用例。
 *
 * 自动刷新遵循"先抓取并完整校验，再在已确认覆盖范围内原子替换"；
 * 抓取失败时保留旧证据，避免一次网络抖动让原本可运行的历史回测开始失败。
 */
export class EvidenceService {
  constructor(
    private readonly database: LocalDatabase,
    private readonly catalog: CatalogService,
  ) {}

  async refreshTradingInterruptions(
    symbols: readonly string[],
    startDate: string,
    endDate: string,
  ): Promise<void> {
    if (!symbols.length) return;
    const uniqueSymbols = [...new Set(symbols)];
    const etfSymbols = uniqueSymbols.filter(isEtfSymbol);
    const stockSymbols = uniqueSymbols.filter(
      (symbol) => !isEtfSymbol(symbol),
    );

    // 股票停牌证据：东财个股日历主源 + 独立停复牌日历备用（主备路由）
    if (stockSymbols.length) {
      try {
        const result = await fetchTradingSuspensions(
          stockSymbols,
          startDate,
          endDate,
        );
        const sourcesToReplace = result.fallbackUsed
          ? [result.sourceKey]
          : AUTOMATIC_SUSPEND_SOURCES;
        for (const symbol of stockSymbols) {
          const interruptions = result.rows.filter(
            (row) => row.symbol === symbol,
          );
          this.database.replaceTradingInterruptionsInRangeBySourcesAtomically({
            symbol,
            sources: sourcesToReplace,
            byStartDate: result.byStartDate,
            startDate: result.coverageStart,
            endDate: result.coverageEnd,
            interruptions,
          });
          this.database.log(
            "info",
            `自动获取停牌证据：${symbol} ${interruptions.length} 条，来源=${result.sourceKey}，覆盖=${result.coverageStart}..${result.coverageEnd}`,
          );
        }
        if (
          result.fallbackUsed ||
          result.partialCoverage ||
          result.unresolvedOpenIntervals > 0
        ) {
          this.database.log(
            "warn",
            `停牌证据自动同步降级：来源=${result.sourceKey}，覆盖=${result.coverageStart}..${result.coverageEnd}，未闭合区间=${result.unresolvedOpenIntervals}${result.fallbackReason ? `，主源失败=${result.fallbackReason}` : ""}`,
          );
        }
      } catch (error) {
        // 主备源均失败或结构不完整时不进入替换事务，全部旧证据保留。
        this.database.log(
          "warn",
          `股票停牌证据获取失败(${stockSymbols.join(",")})，旧证据保留：${error instanceof Error ? error.message : String(error)}`,
        );
      }
    }

    // ETF 停牌证据：东财基金公告源（RPT_STOCKCALENDAR 不收录 ETF 事件）
    if (etfSymbols.length) {
      try {
        const result = await fetchEastmoneyFundAnnouncementSuspensions(
          etfSymbols,
          startDate,
          endDate,
        );
        for (const symbol of etfSymbols) {
          const interruptions = result.rows.filter(
            (row) => row.symbol === symbol,
          );
          this.database.replaceTradingInterruptionsInRangeBySourcesAtomically({
            symbol,
            sources: [EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE],
            startDate: result.coverageStart,
            endDate: result.coverageEnd,
            interruptions,
          });
          this.database.log(
            "info",
            `自动获取ETF停牌证据：${symbol} ${interruptions.length} 条，来源=${result.sourceKey}，覆盖=${result.coverageStart}..${result.coverageEnd}`,
          );
        }
      } catch (error) {
        // 基金公告源失败时不进入替换事务，旧证据保留。
        this.database.log(
          "warn",
          `ETF停牌证据获取失败(${etfSymbols.join(",")})，旧证据保留：${error instanceof Error ? error.message : String(error)}`,
        );
      }
    }
  }

  list(symbol?: string): SecurityTradingInterruptionView[] {
    const names = new Map(
      this.catalog.localStockUniverse().map((instrument) => [
        instrument.symbol,
        instrument.name,
      ]),
    );
    const interruptions = symbol
      ? this.database.listTradingInterruptionsBySymbol(symbol)
      : this.database.listTradingInterruptions();
    return interruptions.map((interruption) => ({
      ...interruption,
      securityName: names.get(interruption.symbol) ?? "未收录",
    }));
  }

  add(
    input: Omit<SecurityTradingInterruption, "fetchedAt"> & {
      fetchedAt?: string;
    },
  ): SecurityTradingInterruption {
    const interruption: SecurityTradingInterruption = {
      symbol: input.symbol,
      startDate: input.startDate,
      endDate: input.endDate,
      reason: input.reason,
      source: input.source,
      fetchedAt: input.fetchedAt ?? new Date().toISOString(),
      ...(input.sourceId ? { sourceId: input.sourceId } : {}),
    };
    this.database.insertTradingInterruption(interruption);
    this.database.log(
      "info",
      `录入停复牌证据：${input.symbol} ${input.startDate}..${input.endDate} (${input.reason})`,
    );
    return interruption;
  }

  remove(input: {
    symbol: string;
    startDate: string;
    endDate: string;
    reason: SecurityTradingInterruption["reason"];
  }): void {
    this.database.deleteTradingInterruption(input);
    this.database.log(
      "info",
      `删除停复牌证据：${input.symbol} ${input.startDate}..${input.endDate} (${input.reason})`,
    );
  }
}
