import type {
  LedgerEntry,
  MarketDataCacheEntry,
  MarketDataIssue,
} from "../../shared/contracts";
import { fetchMarketPrices } from "../data/marketDataProvider";
import { addDays, currentMarketDate } from "../domain/dateUtils";
import {
  latestCompletedTradingDate,
  latestWeekdayCandidate,
} from "../domain/marketCalendar";
import { activeLedgerEntries } from "../domain/ledgerReducer";
import type { LocalDatabase } from "../storage/database";
import {
  confirmedCoverageThrough,
  normalizeLivePriceRanges,
  type LivePriceRange,
} from "./livePriceRanges";

/**
 * 实盘行情补齐的单一实现。
 *
 * 持仓刷新与收益日历都需要"按缺失区间取数 → 逐区间判定尾部与数据质量 →
 * 原子写入覆盖"，这里只实现一次；调用方只负责把结构化事件翻译成各自文案。
 */
export type LivePriceSyncEventKind =
  | "tail_incomplete"
  | "data_quality"
  | "fetch_failed";

export interface LivePriceSyncEvent {
  kind: LivePriceSyncEventKind;
  symbol: string;
  startDate: string;
  endDate: string;
  detail: string;
}

export interface LivePriceSyncResult {
  events: LivePriceSyncEvent[];
  snapshots: MarketDataCacheEntry[];
}

export interface LivePriceSyncOptions {
  /** 已知上市日；用于区分新上市证券的预期前置缺口与接口截断。 */
  listingDates?: ReadonlyMap<string, string | undefined>;
}

export function liveDataSnapshot(
  database: LocalDatabase,
  entries?: LedgerEntry[],
): {
  entries: LedgerEntry[];
  prices: ReturnType<LocalDatabase["listLiveMarketPrices"]>;
  coverage: ReturnType<LocalDatabase["listLiveMarketCoverage"]>;
} {
  const loaded = entries ?? database.listLedger();
  const { effective } = activeLedgerEntries(loaded, currentMarketDate());
  const symbols = [
    ...new Set(effective.flatMap((entry) => entry.symbol ?? [])),
  ];
  return {
    entries: loaded,
    prices: database.listLiveMarketPrices(symbols),
    coverage: database.listLiveMarketCoverage(symbols),
  };
}

/** 请求区间中尚未被已确认覆盖覆盖的部分。 */
export function missingLivePriceRanges(
  database: LocalDatabase,
  requested: readonly LivePriceRange[],
): LivePriceRange[] {
  // 局部补齐也要重取相交的整个 partial 覆盖，防止级联删除区间两侧的报价。
  const expanded = requested.map((range) => {
    const partials = database.listLiveMarketCoverage([range.symbol])
      .filter((row) => row.adjustment === "none" && row.resultStatus === "partial");
    let { startDate, endDate } = range;
    let changed: boolean;
    do {
      changed = false;
      for (const part of partials) {
        if (part.requestedFrom > endDate || part.requestedThrough < startDate) continue;
        if (part.requestedFrom < startDate) {
          startDate = part.requestedFrom;
          changed = true;
        }
        if (part.requestedThrough > endDate) {
          endDate = part.requestedThrough;
          changed = true;
        }
      }
    } while (changed);
    return { ...range, startDate, endDate };
  });
  return normalizeLivePriceRanges(expanded).flatMap((range) => {
    const coverage = database
      .listLiveMarketCoverage([range.symbol])
      .filter((item) => item.adjustment === "none")
      .sort((left, right) =>
        left.requestedFrom.localeCompare(right.requestedFrom),
      );
    const missing: LivePriceRange[] = [];
    let cursor = range.startDate;
    for (const item of coverage) {
      const coveredThrough = confirmedCoverageThrough(item);
      if (!coveredThrough || coveredThrough < cursor) continue;
      if (item.requestedFrom > range.endDate) break;
      if (item.requestedFrom > cursor) {
        missing.push({
          ...range,
          startDate: cursor,
          endDate: addDays(item.requestedFrom, -1),
        });
      }
      if (coveredThrough >= cursor) {
        cursor = addDays(coveredThrough, 1);
      }
      if (cursor > range.endDate) break;
    }
    if (cursor <= range.endDate) {
      missing.push({ ...range, startDate: cursor });
    }
    return missing.filter(
      (candidate) => candidate.startDate <= candidate.endDate,
    );
  });
}

/** 最近一个已完成收盘的交易日（考虑 15:10 收盘缓冲）。 */
export function completedMarketDate(
  database: LocalDatabase,
  now = new Date(),
): string {
  const knownTradingDate = latestCompletedTradingDate(
    now,
    database.listLiveMarketDates(),
  );
  const requestCandidate = latestWeekdayCandidate(now);
  return knownTradingDate && knownTradingDate > requestCandidate
    ? knownTradingDate
    : requestCandidate;
}

function errorIssuesInRange(
  issues: readonly MarketDataIssue[],
  startDate: string,
  endDate: string,
): MarketDataIssue[] {
  return issues.filter(
    (issue) =>
      issue.severity === "error" &&
      (!issue.date || (issue.date >= startDate && issue.date <= endDate)),
  );
}

function formatIssues(
  issues: readonly MarketDataIssue[],
): string {
  return issues
    .map((issue) => (issue.date ? `${issue.date} ${issue.message}` : issue.message))
    .join("；");
}

export async function synchronizeLivePriceRanges(
  database: LocalDatabase,
  ranges: readonly LivePriceRange[],
  options: LivePriceSyncOptions = {},
): Promise<LivePriceSyncResult> {
  const normalized = normalizeLivePriceRanges(ranges);
  const snapshots: MarketDataCacheEntry[] = [];
  const events: LivePriceSyncEvent[] = [];

  for (const range of missingLivePriceRanges(database, normalized)) {
    try {
      const interruptions = database.listTradingInterruptionsInRange(
        range.symbol,
        range.startDate,
        range.endDate,
      );
      const response = await fetchMarketPrices(
        range.symbol,
        range.startDate,
        range.endDate,
        options.listingDates?.get(range.symbol),
        interruptions,
      );
      const rangeErrors = errorIssuesInRange(
        response.issues,
        range.startDate,
        range.endDate,
      );
      const hasError = rangeErrors.length > 0;
      // 失败重试不能抹掉此前已缓存的有效收盘价。保留原覆盖继续标记为 partial。
      const replacing = database.listLiveMarketCoverage([range.symbol]).some(
        (row) => row.resultStatus === "partial" &&
          row.requestedFrom <= range.endDate && row.requestedThrough >= range.startDate,
      );
      if (replacing && (hasError || response.tailStatus === "incomplete")) {
        events.push({
          kind: hasError ? "data_quality" : "tail_incomplete",
          ...range,
          detail: `本次重试仍不完整，保留原覆盖。${formatIssues(response.issues)}`,
        });
        continue;
      }
      snapshots.push({
        symbol: range.symbol,
        prices: response.rows,
        dividends: [],
        provenance: response.provenance,
        requestedFrom: range.startDate,
        requestedThrough: range.endDate,
        ...(hasError
          ? {
              resultStatus: "partial" as const,
              issues: rangeErrors,
            }
          : {}),
      });
      if (response.tailStatus === "incomplete") {
        events.push({
          kind: "tail_incomplete",
          symbol: range.symbol,
          startDate: range.startDate,
          endDate: range.endDate,
          detail:
            formatIssues(response.issues) ||
            `仅更新至 ${response.dataCutoff ?? "暂无可用日期"}`,
        });
      }
      if (hasError) {
        events.push({
          kind: "data_quality",
          symbol: range.symbol,
          startDate: range.startDate,
          endDate: range.endDate,
          detail: formatIssues(rangeErrors),
        });
      }
    } catch (error) {
      events.push({
        kind: "fetch_failed",
        symbol: range.symbol,
        startDate: range.startDate,
        endDate: range.endDate,
        detail: error instanceof Error ? error.message : String(error),
      });
    }
  }

  if (snapshots.length) {
    database.saveLiveMarketPriceSnapshots(snapshots);
  }
  return { events, snapshots };
}
