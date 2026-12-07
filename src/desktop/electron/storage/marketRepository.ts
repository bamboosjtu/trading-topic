import BetterSqlite3 from "better-sqlite3";
import type {
  MarketDataCacheEntry,
  StoredMarketCoverage,
  StoredMarketPrice,
} from "../../shared/contracts";
import { buildInsertSql, rows } from "./dbUtil";

/**
 * market_prices / live_market_prices 共享的列定义与行映射。
 *
 * 两张表的非 live 列完全一致（symbol..adjustment），live 表通过 coverage_id
 * 关联 live_market_coverage。集中列定义避免 INSERT 与 SELECT
 * 在多处各写一份、漂移后不易发现。
 */
export const MARKET_PRICE_COLUMNS = [
  "symbol",
  "trade_date",
  "close",
  "source",
  "primary_source",
  "fallback_used",
  "fallback_reason",
  "fetched_at",
  "data_cutoff",
  "adjustment",
] as const;
export const LIVE_MARKET_PRICE_COLUMNS = [
  ...MARKET_PRICE_COLUMNS,
  "coverage_id",
] as const;
export const LIVE_MARKET_COVERAGE_COLUMNS = [
  "coverage_id",
  "symbol",
  "requested_from",
  "requested_through",
  "source",
  "primary_source",
  "fallback_used",
  "fallback_reason",
  "fetched_at",
  "data_cutoff",
  "adjustment",
  "empty_evidence",
  "result_status",
  "issues_json",
] as const;

interface MarketPriceRow {
  symbol: string;
  trade_date: string;
  close: number;
  source: string;
  primary_source: string;
  fallback_used: number;
  fallback_reason: string | null;
  fetched_at: string;
  data_cutoff: string;
  adjustment: "none" | "qfq";
  coverage_id: number;
}

/** 将 live_market_prices SQL 行映射为 StoredMarketPrice。 */
function mapStoredMarketPrice(row: MarketPriceRow): StoredMarketPrice {
  return {
    symbol: row.symbol,
    date: row.trade_date,
    close: row.close,
    source: row.source as "tencent" | "sina",
    primarySource: row.primary_source as "tencent",
    fallbackUsed: Boolean(row.fallback_used),
    ...(row.fallback_reason
      ? { fallbackReason: row.fallback_reason }
      : {}),
    fetchedAt: row.fetched_at,
    dataCutoff: row.data_cutoff,
    adjustment: row.adjustment,
  };
}

interface MarketCoverageRow {
  coverage_id: number;
  symbol: string;
  requested_from: string;
  requested_through: string;
  source: "tencent" | "sina";
  primary_source: "tencent";
  fallback_used: number;
  fallback_reason: string | null;
  fetched_at: string;
  data_cutoff: string | null;
  adjustment: "none" | "qfq";
  empty_evidence: "exchange_calendar" | "outside_listing" | null;
  result_status: "data" | "empty" | "partial";
  issues_json: string | null;
}

/** issues_json 数组元素的合法值集合。 */
const VALID_ISSUE_TYPES = new Set([
  "invalid_ohlcv",
  "invalid_date",
  "duplicate",
  "gap",
]);
const VALID_ISSUE_SEVERITIES = new Set(["warning", "error"]);

/** 逐项校验 issues_json 数组元素结构。 */
function validateIssueItems(
  parsed: unknown[],
): StoredMarketCoverage["issues"] {
  const valid: NonNullable<StoredMarketCoverage["issues"]> = [];
  for (const item of parsed) {
    if (typeof item !== "object" || item === null) continue;
    const obj = item as Record<string, unknown>;
    const type = obj.type;
    const severity = obj.severity;
    const message = obj.message;
    const date = obj.date;
    if (
      typeof type !== "string" ||
      !VALID_ISSUE_TYPES.has(type) ||
      typeof severity !== "string" ||
      !VALID_ISSUE_SEVERITIES.has(severity) ||
      typeof message !== "string" ||
      message.length === 0
    ) {
      continue;
    }
    if (date !== undefined && (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date))) {
      continue;
    }
    const issue: NonNullable<StoredMarketCoverage["issues"]>[number] = {
      type: type as NonNullable<StoredMarketCoverage["issues"]>[number]["type"],
      severity: severity as "warning" | "error",
      message,
    };
    if (typeof date === "string") issue.date = date;
    valid.push(issue);
  }
  return valid;
}

/** 将 live_market_coverage SQL 行映射为 StoredMarketCoverage。 */
function mapStoredMarketCoverage(row: MarketCoverageRow): StoredMarketCoverage {
  let issues: StoredMarketCoverage["issues"] | undefined;
  let corrupted = false;
  if (row.issues_json) {
    try {
      const parsed = JSON.parse(row.issues_json) as unknown;
      if (Array.isArray(parsed)) {
        // 逐项校验数组元素结构，过滤掉字段不合法的条目
        issues = validateIssueItems(parsed);
      } else {
        throw new Error("issues_json 不是数组");
      }
    } catch {
      corrupted = true;
    }
  }
  // 损坏的 issues_json 不能静默降级为无问题详情。
  // partial 覆盖必须保留至少一个通用 error，否则读模型会错误恢复为 ready。
  if (
    row.result_status === "partial" &&
    (corrupted || !issues || !issues.some((issue) => issue.severity === "error"))
  ) {
    issues = [
      {
        type: "invalid_ohlcv",
        severity: "error",
        message: corrupted
          ? "覆盖问题详情损坏，无法解析 issues_json"
          : "覆盖问题详情损坏或缺少 error 级别问题",
      },
    ];
  }
  return {
    coverageId: row.coverage_id,
    symbol: row.symbol,
    requestedFrom: row.requested_from,
    requestedThrough: row.requested_through,
    source: row.source,
    primarySource: row.primary_source,
    fallbackUsed: Boolean(row.fallback_used),
    ...(row.fallback_reason
      ? { fallbackReason: row.fallback_reason }
      : {}),
    fetchedAt: row.fetched_at,
    dataCutoff: row.data_cutoff,
    adjustment: row.adjustment,
    ...(row.empty_evidence
      ? { emptyEvidence: row.empty_evidence }
      : {}),
    resultStatus: row.result_status,
    ...((issues && issues.length) ? { issues } : {}),
  };
}

export function insertMarketData(
  database: BetterSqlite3.Database,
  entry: MarketDataCacheEntry,
): void {
  if (entry.provenance.adjustment !== "none") {
    throw new Error(
      "回测行情只能缓存不复权价格；前复权 K 线不进入市场行情表",
    );
  }
  const dataCutoff =
    entry.provenance.dataCutoff ?? entry.prices.at(-1)?.date;
  if (!dataCutoff && entry.prices.length) {
    throw new Error("行情快照包含价格但缺少实际数据截止日");
  }
  const insertPrice = database.prepare(
    buildInsertSql("market_prices", MARKET_PRICE_COLUMNS, true),
  );
  const insertAction = database.prepare(
    "INSERT OR REPLACE INTO corporate_actions(symbol, event_date, payload_json) VALUES (?, ?, ?)",
  );
  for (const row of entry.prices) {
    insertPrice.run(
      entry.symbol,
      row.date,
      row.close,
      entry.provenance.source,
      entry.provenance.primarySource ?? "tencent",
      entry.provenance.fallbackUsed ? 1 : 0,
      entry.provenance.fallbackReason ?? null,
      entry.provenance.fetchedAt,
      dataCutoff,
      entry.provenance.adjustment,
    );
  }
  for (const event of entry.dividends) {
    insertAction.run(entry.symbol, event.date, JSON.stringify(event));
  }
}

export function saveLiveMarketPriceSnapshots(
  database: BetterSqlite3.Database,
  entries: MarketDataCacheEntry[],
): void {
  // 实盘估值只接受不复权收盘价；主键 (symbol, trade_date) 不含 adjustment，
  // 混入前复权行会让估值静默使用错误价格。
  const misadjusted = entries.find(
    (entry) => entry.provenance.adjustment !== "none",
  );
  if (misadjusted) {
    throw new Error(
      `实盘行情只能缓存不复权价格：${misadjusted.symbol} 携带 ${misadjusted.provenance.adjustment}`,
    );
  }
  const insertPrice = database.prepare(
    buildInsertSql("live_market_prices", LIVE_MARKET_PRICE_COLUMNS, true),
  );
  const insertCoverage = database.prepare(
    buildInsertSql(
      "live_market_coverage",
      LIVE_MARKET_COVERAGE_COLUMNS,
      true,
    ),
  );
  // 写入前检测新价格行是否与已有价格行冲突（同 symbol + trade_date）。
  // live_market_prices 主键为 (symbol, trade_date)，INSERT OR REPLACE 会将
  // 已有价格行的 coverage_id 切换到新覆盖，导致旧覆盖失去价格行、备份校验失败。
  // - 旧 partial 覆盖未确认完整，允许删除后替换。
  // - 旧 data/empty 覆盖已确认，禁止价格行冲突。
  const deleteCoverage = database.prepare(
    "DELETE FROM live_market_coverage WHERE coverage_id = ?",
  );
  database.transaction(() => {
    for (const entry of entries) {
      const requestedFrom =
        entry.requestedFrom ?? entry.prices[0]?.date;
      const requestedThrough =
        entry.requestedThrough ??
        entry.prices.at(-1)?.date ??
        entry.provenance.dataCutoff;
      if (!requestedFrom || !requestedThrough) {
        throw new Error("行情覆盖记录缺少请求起止日期");
      }
      if (
        !entry.prices.length &&
        !entry.provenance.emptyEvidence
      ) {
        throw new Error(
          "空行情覆盖缺少独立交易日历或证券存续期证据，拒绝持久化",
        );
      }
      if (
        !entry.prices.length &&
        entry.provenance.dataCutoff !== null
      ) {
        throw new Error("空行情覆盖不能包含实际数据截止日");
      }
      const actualDataCutoff = entry.prices
        .map((row) => row.date)
        .sort()
        .at(-1) ?? null;
      if (
        entry.prices.length &&
        (entry.provenance.emptyEvidence ||
          !actualDataCutoff ||
          entry.provenance.dataCutoff !== actualDataCutoff)
      ) {
        throw new Error(
          "非空行情覆盖的实际数据截止日或空区间证据不一致",
        );
      }
      // resultStatus 优先取 entry 显式标记；未标记时按是否有价格推导。
      // partial 仅在非空（有价格）时有效；空覆盖不允许 partial。
      const resultStatus: "data" | "empty" | "partial" =
        entry.resultStatus === "partial" && entry.prices.length
          ? "partial"
          : entry.prices.length
            ? "data"
            : "empty";
      // 写入时强制校验 issues 完整性，防止导出备份又无法通过自己的恢复校验。
      // - partial 必须至少有一个 severity: error 的问题
      // - 非 partial 禁止携带 issues
      if (resultStatus === "partial") {
        const errorIssues = (entry.issues ?? []).filter(
          (issue) => issue.severity === "error",
        );
        if (errorIssues.length === 0) {
          throw new Error(
            `partial 覆盖必须至少包含一个 error 级别问题：${entry.symbol} ${requestedFrom}..${requestedThrough}`,
          );
        }
      } else if (entry.issues && entry.issues.length) {
        throw new Error(
          `非 partial 覆盖禁止携带 issues：${entry.symbol} ${requestedFrom}..${requestedThrough}`,
        );
      }
      // 检测新价格行是否与已有价格行冲突（同 symbol + trade_date）。
      if (entry.prices.length) {
        const dates = entry.prices.map((row) => row.date);
        const placeholders = dates.map(() => "?").join(", ");
        const existing = database
          .prepare(
            `SELECT p.trade_date, p.coverage_id, c.result_status
             FROM live_market_prices p
             JOIN live_market_coverage c ON p.coverage_id = c.coverage_id
             WHERE p.symbol = ? AND p.trade_date IN (${placeholders})`,
          )
          .all(entry.symbol, ...dates) as Array<{
            trade_date: string;
            coverage_id: number;
            result_status: "data" | "empty" | "partial";
          }>;
        const partialsToDelete = new Set<number>();
        const conflicts: string[] = [];
        for (const row of existing) {
          if (row.result_status === "partial") {
            // 旧 partial 覆盖未确认完整，允许被新覆盖替换。
            partialsToDelete.add(row.coverage_id);
          } else {
            conflicts.push(`${row.trade_date}（覆盖 ${row.coverage_id}）`);
          }
        }
        if (conflicts.length) {
          throw new Error(
            `行情价格行冲突：${entry.symbol} 日期 ${conflicts.join("、")} ` +
              `已属于已确认覆盖；禁止写入以避免价格行归属漂移`,
          );
        }
        for (const id of partialsToDelete) {
          deleteCoverage.run(id);
        }
      }
      const coverageResult = insertCoverage.run(
        null,
        entry.symbol,
        requestedFrom,
        requestedThrough,
        entry.provenance.source,
        entry.provenance.primarySource ?? "tencent",
        entry.provenance.fallbackUsed ? 1 : 0,
        entry.provenance.fallbackReason ?? null,
        entry.provenance.fetchedAt,
        actualDataCutoff,
        entry.provenance.adjustment,
        entry.provenance.emptyEvidence ?? null,
        resultStatus,
        // partial 覆盖持久化 error 级别问题列表，用于审计和 confirmedCoverageThrough。
        resultStatus === "partial" && entry.issues?.length
          ? JSON.stringify(entry.issues)
          : null,
      );
      const coverageId = Number(coverageResult.lastInsertRowid);
      for (const row of entry.prices) {
        insertPrice.run(
          entry.symbol,
          row.date,
          row.close,
          entry.provenance.source,
          entry.provenance.primarySource ?? "tencent",
          entry.provenance.fallbackUsed ? 1 : 0,
          entry.provenance.fallbackReason ?? null,
          entry.provenance.fetchedAt,
          entry.provenance.dataCutoff ?? row.date,
          entry.provenance.adjustment,
          coverageId,
        );
      }
    }
  })();
}

export function listLiveMarketPrices(
  database: BetterSqlite3.Database,
  symbols?: readonly string[],
): StoredMarketPrice[] {
  const parameters = symbols ? [...symbols] : [];
  if (symbols && !symbols.length) return [];
  const where = symbols
    ? `WHERE symbol IN (${symbols.map(() => "?").join(", ")})`
    : "";
  return rows<MarketPriceRow>(
    database,
    `SELECT ${LIVE_MARKET_PRICE_COLUMNS.join(", ")}
     FROM live_market_prices
     ${where}
     ORDER BY symbol, trade_date`,
    parameters,
  ).map(mapStoredMarketPrice);
}

export function listLiveMarketCoverage(
  database: BetterSqlite3.Database,
  symbols?: readonly string[],
): StoredMarketCoverage[] {
  const parameters = symbols ? [...symbols] : [];
  if (symbols && !symbols.length) return [];
  const where = symbols
    ? `WHERE symbol IN (${symbols.map(() => "?").join(", ")})`
    : "";
  return rows<MarketCoverageRow>(
    database,
    `SELECT ${LIVE_MARKET_COVERAGE_COLUMNS.join(", ")}
     FROM live_market_coverage
     ${where}
     ORDER BY symbol, requested_from, requested_through`,
    parameters,
  ).map(mapStoredMarketCoverage);
}

export function listLiveMarketDates(database: BetterSqlite3.Database): string[] {
  return rows<{ trade_date: string }>(
    database,
    "SELECT DISTINCT trade_date FROM live_market_prices ORDER BY trade_date",
  ).map((row) => row.trade_date);
}
