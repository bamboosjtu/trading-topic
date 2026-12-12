import type {
  IncomeCalendarQuery,
  IncomeCalendarView,
  MarketRefreshResult,
  PositionsOverview,
} from "../../shared/contracts";
import { LIVE_PRICE_REFRESH_LOOKBACK_MONTHS } from "../../shared/constants";
import { addMonths, currentMarketDate, monthEnd } from "../domain/dateUtils";
import { buildIncomeCalendar } from "../domain/incomeCalendar";
import {
  assertOfficialEndYear,
  expectedTradingDatesInRange,
  hasOfficialCalendar,
  latestTradingDateInMonth,
} from "../domain/marketCalendar";
import { buildPositionsOverview } from "../domain/positionsView";
import type { LocalDatabase } from "../storage/database";
import {
  incomeCalendarPriceRanges,
  normalizeLivePriceRanges,
} from "./livePriceRanges";
import {
  completedMarketDate,
  liveDataSnapshot,
  missingLivePriceRanges,
  synchronizeLivePriceRanges,
  type LivePriceSyncEvent,
} from "./livePriceSync";
import type { CatalogService } from "./catalogService";
import type { DividendService } from "./dividendService";
import type { EvidenceService } from "./evidenceService";

function formatIncomeCalendarIssue(event: LivePriceSyncEvent): string {
  const prefix = `${event.symbol} ${event.startDate}..${event.endDate}`;
  switch (event.kind) {
    case "tail_incomplete":
      return `${prefix} 行情尾部不完整：${event.detail}`;
    case "data_quality":
      return `${prefix} 行情存在 error 级别问题，覆盖标记为 partial：${event.detail}`;
    case "fetch_failed":
      return `${prefix} 行情补齐失败：${event.detail}`;
  }
}

/**
 * 实盘用例：持仓估值、行情刷新与收益日历。
 *
 * 行情补齐全部委托 `synchronizeLivePriceRanges`，本类只负责取数范围、
 * 截止日推导与页面状态（partial / stale）。
 */
export class LiveService {
  constructor(
    private readonly database: LocalDatabase,
    private readonly catalog: CatalogService,
    private readonly evidence: EvidenceService,
    private readonly dividends: DividendService,
  ) {}

  getPositionsOverview(): PositionsOverview {
    const snapshot = liveDataSnapshot(this.database);
    const factAsOfDate = currentMarketDate();
    const valuationCutoff = completedMarketDate(this.database);
    return buildPositionsOverview(
      snapshot.entries,
      snapshot.prices,
      this.catalog.localStockUniverse(),
      { factAsOfDate, valuationCutoff },
      snapshot.coverage,
    );
  }

  async refreshPositionsMarket(): Promise<MarketRefreshResult> {
    const symbols = this.getPositionsOverview().positions.map(
      (position) => position.symbol,
    );
    if (!symbols.length) {
      return {
        overview: this.getPositionsOverview(),
        requestedCutoff: null,
        actualCutoff: null,
        tailStatus: "complete",
        issues: [],
      };
    }
    const endDate = completedMarketDate(this.database);
    assertOfficialEndYear(endDate);
    const startDate = addMonths(
      endDate,
      -LIVE_PRICE_REFRESH_LOOKBACK_MONTHS,
    );
    // 自动获取停牌证据和分红候选——不阻断行情刷新主流程
    await this.evidence.refreshTradingInterruptions(symbols, startDate, endDate);
    await this.dividends.discoverPendingDividends().catch((error) => {
      this.database.log(
        "warn",
        `分红候选自动发现失败：${error instanceof Error ? error.message : String(error)}`,
      );
    });

    const listingDates = new Map(
      this.catalog
        .localStockUniverse()
        .map((stock) => [stock.symbol, stock.listingDate]),
    );
    const { events } = await synchronizeLivePriceRanges(
      this.database,
      normalizeLivePriceRanges(
        symbols.map((symbol) => ({ symbol, startDate, endDate })),
      ),
      { listingDates },
    );

    const fetchIssues: string[] = [];
    let hasDataQualityError = false;
    for (const event of events) {
      if (event.kind === "tail_incomplete") {
        fetchIssues.push(`${event.symbol} 行情尾部不完整：${event.detail}`);
      } else if (event.kind === "data_quality") {
        hasDataQualityError = true;
        fetchIssues.push(`${event.symbol} 行情数据质量问题：${event.detail}`);
      } else {
        fetchIssues.push(
          `${event.symbol} ${event.startDate}..${event.endDate} 行情补齐失败：${event.detail}`,
        );
      }
    }

    const latestBySymbol = new Map<string, string>();
    for (const row of this.database.listLiveMarketPrices(symbols)) {
      if (row.date > endDate) continue;
      const current = latestBySymbol.get(row.symbol);
      if (!current || row.date > current) {
        latestBySymbol.set(row.symbol, row.date);
      }
    }
    const actualCutoff =
      latestBySymbol.size === symbols.length
        ? [...latestBySymbol.values()].sort()[0]
        : null;
    // tailStatus 只取决于最新正式交易日是否有价格；内部数据质量问题由
    // qualityStatus = partial 表达，两者独立。
    const tailMissingDueToClosure = missingLivePriceRanges(
      this.database,
      symbols.map((symbol) => ({
        symbol,
        startDate: endDate,
        endDate,
      })),
    );
    const hasEndPriceForAll = symbols.every(
      (symbol) => latestBySymbol.get(symbol) === endDate,
    );
    const tailComplete =
      tailMissingDueToClosure.length === 0 || hasEndPriceForAll;
    const overview = this.getPositionsOverview();
    const refreshIssue = tailComplete
      ? null
      : `行情仅更新至 ${actualCutoff ?? "暂无可用日期"}，请求截止 ${endDate} 的尾部尚未确认完整`;
    const issues = [...fetchIssues, ...(refreshIssue ? [refreshIssue] : [])];
    const needsPartial = Boolean(refreshIssue) || hasDataQualityError;
    const resultOverview = needsPartial
      ? {
          ...overview,
          quality: {
            ...overview.quality,
            status: "partial" as const,
            issues: [...new Set([...overview.quality.issues, ...issues])],
          },
        }
      : overview;
    this.database.log(
      tailComplete && !hasDataQualityError ? "info" : "warn",
      tailComplete && !hasDataQualityError
        ? `已刷新实盘行情：${symbols.length} 个标的，${startDate}..${endDate}`
        : refreshIssue ?? "实盘行情存在数据质量问题",
    );
    return {
      overview: resultOverview,
      requestedCutoff: endDate,
      actualCutoff,
      tailStatus: tailComplete ? "complete" : "incomplete",
      issues,
    };
  }

  async getIncomeCalendar(
    query: IncomeCalendarQuery,
  ): Promise<IncomeCalendarView> {
    const today = currentMarketDate();
    const currentMonth = query.month === today.slice(0, 7);
    const requestedMonthEnd =
      currentMonth
        ? completedMarketDate(this.database)
        : monthEnd(query.month);
    const entries = this.database.listLedger();
    const coverage = incomeCalendarPriceRanges(
      entries,
      query,
      requestedMonthEnd,
    );
    const listingDates = new Map(
      this.catalog
        .localStockUniverse()
        .map((stock) => [stock.symbol, stock.listingDate]),
    );
    const { events } = await synchronizeLivePriceRanges(
      this.database,
      coverage,
      { listingDates },
    );
    const issues = events.map(formatIncomeCalendarIssue);
    const snapshot = liveDataSnapshot(this.database, entries);
    // 估值边界由日历确定，不能用供应商恰好返回的最后一行缩短整月。
    const official = hasOfficialCalendar(Number(query.month.slice(0, 4)));
    const valuationCutoff = currentMonth
      ? requestedMonthEnd
      : official
        ? expectedTradingDatesInRange(`${query.month}-01`, requestedMonthEnd).at(-1) ?? null
        : latestTradingDateInMonth(query.month, this.database.listLiveMarketDates());
    const factAsOfDate = [
      monthEnd(query.month),
      today,
    ].sort()[0];
    return buildIncomeCalendar(
      snapshot.entries,
      snapshot.prices,
      this.catalog.localStockUniverse(),
      query,
      issues,
      { factAsOfDate, valuationCutoff },
      snapshot.coverage,
    );
  }
}
