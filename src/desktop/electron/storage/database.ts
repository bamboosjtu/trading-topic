import BetterSqlite3 from "better-sqlite3";
import { RECENT_BACKTEST_EXPERIMENT_LIMIT } from "../../shared/constants";
import type {
  AppSettings,
  BacktestExperiment,
  BacktestExperimentSummary,
  BacktestResult,
  BacktestWorkspaceState,
  BackupPayload,
  DirectoryProvenance,
  LedgerEntry,
  MarketDataCacheEntry,
  PendingDividend,
  PendingDividendStatus,
  SecurityTradingInterruption,
  StoredMarketCoverage,
  StoredMarketPrice,
  StoredStockInfo,
  StockInfo,
  ValidatedBackupPayload,
} from "../../shared/contracts";
import { rows } from "./dbUtil";
import { assertBacktestDataQuality } from "../domain/backtestDataQuality";
import {
  DEFAULT_SETTINGS,
  SCHEMA_FINGERPRINT,
  SCHEMA_VERSION,
  initializeSchema,
} from "./schema";
import {
  addLedger as addLedgerEntry,
  addLedgerEntries as addLedgerEntriesTo,
  listLedger as listLedgerFrom,
} from "./ledgerRepository";
import {
  deleteBacktestExperiment as deleteBacktestExperimentFrom,
  getBacktest as getBacktestFrom,
  getBacktestExperiment as getBacktestExperimentFrom,
  getBacktestWorkspace as getBacktestWorkspaceFrom,
  listBacktestExperiments as listBacktestExperimentsFrom,
  saveBacktestExperimentWithMarketData as saveBacktestExperimentWithMarketDataFrom,
  saveBacktestWorkspace as saveBacktestWorkspaceFrom,
} from "./backtestRepository";
import {
  listLiveMarketCoverage as listLiveMarketCoverageFrom,
  listLiveMarketDates as listLiveMarketDatesFrom,
  listLiveMarketPrices as listLiveMarketPricesFrom,
  saveLiveMarketPriceSnapshots as saveLiveMarketPriceSnapshotsFrom,
} from "./marketRepository";
import {
  confirmPendingDividendAtomically as confirmPendingDividendAtomicallyFrom,
  deleteAllPendingDividends as deleteAllPendingDividendsFrom,
  findPendingDividend as findPendingDividendFrom,
  getPendingDividend as getPendingDividendFrom,
  insertPendingDividend as insertPendingDividendFrom,
  insertPendingDividends as insertPendingDividendsFrom,
  listPendingDividends as listPendingDividendsFrom,
  listPendingDividendsByStatus as listPendingDividendsByStatusFrom,
  updatePendingDividendStatus as updatePendingDividendStatusFrom,
} from "./pendingDividendRepository";
import {
  deleteAllTradingInterruptions as deleteAllTradingInterruptionsFrom,
  deleteTradingInterruption as deleteTradingInterruptionFrom,
  deleteTradingInterruptionsBySymbolAndSource as deleteTradingInterruptionsBySymbolAndSourceFrom,
  insertTradingInterruption as insertTradingInterruptionFrom,
  insertTradingInterruptions as insertTradingInterruptionsFrom,
  listTradingInterruptions as listTradingInterruptionsFrom,
  listTradingInterruptionsBySymbol as listTradingInterruptionsBySymbolFrom,
  listTradingInterruptionsInRange as listTradingInterruptionsInRangeFrom,
  replaceTradingInterruptionsInRangeBySourcesAtomically as replaceTradingInterruptionsInRangeBySourcesAtomicallyFrom,
  replaceTradingInterruptionsBySourceAtomically as replaceTradingInterruptionsBySourceAtomicallyFrom,
} from "./tradingInterruptionRepository";
import {
  exportBackup as exportBackupFrom,
  restoreBackup as restoreBackupFrom,
} from "./backupRepository";

/** 日志保留条数：仅用于诊断，不需要无限增长。 */
const MAX_LOG_ROWS = 5_000;

export class LocalDatabase {
  private constructor(private readonly database: BetterSqlite3.Database) {}
  static async open(filePath: string): Promise<LocalDatabase> {
    const database = new BetterSqlite3(filePath);
    database.pragma("foreign_keys = ON");
    const store = new LocalDatabase(database);
    try {
      store.initializeSchema();
      // 只有当前 Schema 验证通过后才切换持久化模式，避免打开不兼容
      // 数据库时先写文件头或创建 WAL 辅助文件。
      database.pragma("journal_mode = WAL");
      database.pragma("synchronous = NORMAL");
      return store;
    } catch (error) {
      database.close();
      throw error;
    }
  }

  close(): void {
    if (this.database.open) this.database.close();
  }

  getSchemaVersion(): number {
    return SCHEMA_VERSION;
  }

  // total_changes 只统计本连接，data_version 只反映其他连接已提交的变更。
  // 两者都必须在同一连接上取样、比较。
  backupRevision(): string {
    const local = this.database.prepare("SELECT total_changes()").pluck().get();
    const external = this.database.pragma("data_version", { simple: true });
    return `${local}/${external}`;
  }

  /**
   * 返回当前 Schema 的固定指纹，供调用方在 `validateBackup` 时传入。
   *
   * 暴露此方法是为了让 `restoreBackup` 不再反向依赖 `domain/backupValidation`：
   * 调用方（main 进程）负责先 `validateBackup(payload, version, fingerprint)`，
   * 再用已校验的 `BackupPayload` 调用 `restoreBackup`。
   */
  getSchemaFingerprint(): string {
    return SCHEMA_FINGERPRINT;
  }

  private initializeSchema(): void {
    initializeSchema(this.database);
  }

  log(level: "info" | "warn" | "error", message: string): void {
    // 脱敏规则覆盖常见密钥/凭证形式，避免 token、API key、密码、
    // Authorization 头等敏感信息进入持久化日志。规则按"前缀+值"匹配，
    // 命中后整体替换为 [REDACTED]。
    const sanitized = message
      .replace(/Bearer\s+[A-Za-z0-9._~+-]+/gi, "Bearer [REDACTED]")
      .replace(
        /(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*['"]?[A-Za-z0-9._~+-]{8,}['"]?/gi,
        "$1=[REDACTED]",
      )
      .replace(/sk-[A-Za-z0-9]{16,}/g, "sk-[REDACTED]")
      .slice(0, 2_000);
    this.database
      .prepare(
        "INSERT INTO app_logs(created_at, level, message) VALUES (?, ?, ?)",
      )
      .run(new Date().toISOString(), level, sanitized);
    // 日志是诊断用途，不是业务数据：保留最近 N 条，避免长期使用后
    // 日志导出无限膨胀。
    this.database
      .prepare(
        "DELETE FROM app_logs WHERE id <= (SELECT MAX(id) FROM app_logs) - ?",
      )
      .run(MAX_LOG_ROWS);
  }

  getLogs(): string {
    return rows<{ created_at: string; level: string; message: string }>(
      this.database,
      "SELECT created_at, level, message FROM app_logs ORDER BY id",
    )
      .map((row) => `${row.created_at} [${row.level.toUpperCase()}] ${row.message}`)
      .join("\n");
  }

  /**
   * R1 的费用与口径是产品常量，不提供用户配置。
   * 设置表只用于备份契约的完整性校验；读取时始终返回当前发布常量，
   * 避免旧库中残留的值悄悄改变计算口径。
   */
  getSettings(): AppSettings {
    return { ...DEFAULT_SETTINGS };
  }

  addLedger(entry: LedgerEntry): void {
    addLedgerEntry(this.database, entry);
  }

  addLedgerEntries(entries: readonly LedgerEntry[]): void {
    addLedgerEntriesTo(this.database, entries);
  }

  listLedger(): LedgerEntry[] {
    return listLedgerFrom(this.database);
  }

  saveBacktestExperimentWithMarketData(
    experiment: BacktestExperiment,
    marketData: MarketDataCacheEntry[],
  ): void {
    // 数据质量是回测证据的组成部分，写入前在仓储门面复验；
    // 具体 SQL 仓储不依赖 domain，storage -> domain 的单向依赖只在本层发生。
    assertBacktestDataQuality(experiment.dataQuality, "回测试验数据质量");
    for (const result of experiment.results) {
      assertBacktestDataQuality(
        result.dataQuality,
        `回测结果 ${result.id} 数据质量`,
      );
    }
    saveBacktestExperimentWithMarketDataFrom(
      this.database,
      experiment,
      marketData,
    );
  }

  listBacktestExperiments(
    limit = RECENT_BACKTEST_EXPERIMENT_LIMIT,
  ): BacktestExperimentSummary[] {
    return listBacktestExperimentsFrom(this.database, limit);
  }

  getBacktestExperiment(id: string): BacktestExperiment | null {
    return getBacktestExperimentFrom(this.database, id);
  }

  deleteBacktestExperiment(id: string): void {
    deleteBacktestExperimentFrom(this.database, id);
  }

  getBacktest(id: string): BacktestResult | null {
    return getBacktestFrom(this.database, id);
  }

  replaceStockUniverseType(
    stocks: StockInfo[],
    securityType: "stock" | "etf",
    provenance: DirectoryProvenance,
  ): void {
    if (stocks.some((stock) => stock.securityType !== securityType)) {
      throw new Error("证券目录类型与替换范围不一致");
    }
    const insert = this.database.prepare(
      `INSERT INTO stock_universe(
         symbol, name, security_type, source, primary_source, fallback_used,
         fallback_reason, fetched_at, listing_date
       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    );
    this.database.transaction(() => {
      this.database
        .prepare("DELETE FROM stock_universe WHERE security_type = ?")
        .run(securityType);
      for (const stock of stocks) {
        insert.run(
          stock.symbol,
          stock.name,
          securityType,
          provenance.source,
          provenance.primarySource,
          provenance.fallbackUsed ? 1 : 0,
          provenance.fallbackReason ?? null,
          provenance.fetchedAt,
          stock.listingDate ?? null,
        );
      }
    })();
  }

  listStockUniverse(): StoredStockInfo[] {
    return rows<{
      symbol: string;
      name: string;
      security_type: "stock" | "etf";
      source: string;
      primary_source: string;
      fallback_used: number;
      fallback_reason: string | null;
      fetched_at: string;
      listing_date: string | null;
    }>(
      this.database,
      `SELECT symbol, name, security_type, source, primary_source,
              fallback_used, fallback_reason, fetched_at, listing_date
       FROM stock_universe ORDER BY symbol`,
    ).map((row) => ({
      symbol: row.symbol,
      name: row.name,
      securityType: row.security_type,
      source: row.source,
      primarySource: row.primary_source,
      fallbackUsed: Boolean(row.fallback_used),
      ...(row.fallback_reason
        ? { fallbackReason: row.fallback_reason }
        : {}),
      fetchedAt: row.fetched_at,
      ...(row.listing_date ? { listingDate: row.listing_date } : {}),
    }));
  }

  getDirectoryProvenance(
    securityType: "stock" | "etf",
  ): DirectoryProvenance | null {
    // 直接按 security_type 索引读取单行，避免 listStockUniverse() 全表加载
    // 后在内存中 find。stock_universe 表存在主键索引，但 security_type
    // 没有索引；查询仍能利用 SQLite 的早期终止，返回首条匹配即结束。
    const row = rows<{
      source: string;
      primary_source: string;
      fallback_used: number;
      fallback_reason: string | null;
      fetched_at: string;
    }>(
      this.database,
      `SELECT source, primary_source, fallback_used, fallback_reason,
              fetched_at
         FROM stock_universe
        WHERE security_type = ?
        LIMIT 1`,
      [securityType],
    )[0];
    if (!row) return null;
    return {
      source: row.source,
      primarySource: row.primary_source,
      fallbackUsed: Boolean(row.fallback_used),
      ...(row.fallback_reason
        ? { fallbackReason: row.fallback_reason }
        : {}),
      fetchedAt: row.fetched_at,
    };
  }

  getBacktestWorkspace(): BacktestWorkspaceState | null {
    return getBacktestWorkspaceFrom(this.database);
  }

  saveBacktestWorkspace(state: BacktestWorkspaceState): void {
    saveBacktestWorkspaceFrom(this.database, state);
  }

  saveLiveMarketPriceSnapshots(entries: MarketDataCacheEntry[]): void {
    saveLiveMarketPriceSnapshotsFrom(this.database, entries);
  }

  listLiveMarketPrices(symbols?: readonly string[]): StoredMarketPrice[] {
    return listLiveMarketPricesFrom(this.database, symbols);
  }

  listLiveMarketCoverage(
    symbols?: readonly string[],
  ): StoredMarketCoverage[] {
    return listLiveMarketCoverageFrom(this.database, symbols);
  }

  listLiveMarketDates(): string[] {
    return listLiveMarketDatesFrom(this.database);
  }

  listPendingDividends(): PendingDividend[] {
    return listPendingDividendsFrom(this.database);
  }

  listPendingDividendsByStatus(
    status: PendingDividendStatus,
  ): PendingDividend[] {
    return listPendingDividendsByStatusFrom(this.database, status);
  }

  getPendingDividend(id: string): PendingDividend | null {
    return getPendingDividendFrom(this.database, id);
  }

  insertPendingDividend(candidate: PendingDividend): void {
    insertPendingDividendFrom(this.database, candidate);
  }

  updatePendingDividendStatus(
    id: string,
    status: PendingDividendStatus,
    confirmedAmount?: number,
    linkedEntryId?: string,
  ): void {
    updatePendingDividendStatusFrom(
      this.database,
      id,
      status,
      confirmedAmount,
      linkedEntryId,
    );
  }

  /**
   * 原子地确认待确认分红。
   * 把插入 dividend 流水和更新 pending_dividends 状态放进同一事务，
   * 任一步失败时整体回滚。
   */
  confirmPendingDividendAtomically(params: {
    pendingId: string;
    expectedHoldingQuantity: number;
    dividendEntry: LedgerEntry;
    actualAmount: number;
  }): LedgerEntry {
    return confirmPendingDividendAtomicallyFrom(this.database, params);
  }

  findPendingDividend(
    symbol: string,
    recordDate: string,
  ): PendingDividend | null {
    return findPendingDividendFrom(this.database, symbol, recordDate);
  }

  deleteAllPendingDividends(): void {
    deleteAllPendingDividendsFrom(this.database);
  }

  insertPendingDividends(candidates: readonly PendingDividend[]): void {
    insertPendingDividendsFrom(this.database, candidates);
  }

  /** 列出全部证券级停复牌证据。 */
  listTradingInterruptions(): SecurityTradingInterruption[] {
    return listTradingInterruptionsFrom(this.database);
  }

  /** 列出指定 symbol 的全部停复牌证据。 */
  listTradingInterruptionsBySymbol(
    symbol: string,
  ): SecurityTradingInterruption[] {
    return listTradingInterruptionsBySymbolFrom(this.database, symbol);
  }

  /**
   * 列出与 [startDate, endDate] 区间有交集的停复牌证据。
   *
   * 行情完整性检查在按请求区间裁剪证据时使用，避免把无关历史停牌
   * 也展开成日期集合。
   */
  listTradingInterruptionsInRange(
    symbol: string,
    startDate: string,
    endDate: string,
  ): SecurityTradingInterruption[] {
    return listTradingInterruptionsInRangeFrom(
      this.database,
      symbol,
      startDate,
      endDate,
    );
  }

  /** 写入停复牌证据。 */
  insertTradingInterruption(interruption: SecurityTradingInterruption): void {
    insertTradingInterruptionFrom(this.database, interruption);
  }

  /** 批量写入停复牌证据。 */
  insertTradingInterruptions(
    interruptions: readonly SecurityTradingInterruption[],
  ): void {
    insertTradingInterruptionsFrom(this.database, interruptions);
  }

  /** 备份恢复时清空表。 */
  deleteAllTradingInterruptions(): void {
    deleteAllTradingInterruptionsFrom(this.database);
  }

  /** 按主键删除单条停复牌证据。 */
  deleteTradingInterruption(params: {
    symbol: string;
    startDate: string;
    endDate: string;
    reason: SecurityTradingInterruption["reason"];
  }): void {
    deleteTradingInterruptionFrom(this.database, params);
  }

  /** 自动获取刷新前清除指定 symbol + source 的旧停复牌证据。 */
  deleteTradingInterruptionsBySymbolAndSource(
    symbol: string,
    source: string,
  ): void {
    deleteTradingInterruptionsBySymbolAndSourceFrom(
      this.database,
      symbol,
      source,
    );
  }

  /**
   * 原子替换指定 symbol + source 的全部停复牌证据。
   *
   * 自动获取流程必须使用本方法，而不是先 delete 再 insert 的两步操作，
   * 避免在解析失败或网络抖动时删除已有证据却不写入新数据。
   * 调用方应先完成 fetch + parse + 结构校验后再调用本方法。
   */
  replaceTradingInterruptionsBySourceAtomically(
    symbol: string,
    source: string,
    interruptions: readonly SecurityTradingInterruption[],
  ): void {
    replaceTradingInterruptionsBySourceAtomicallyFrom(
      this.database,
      symbol,
      source,
      interruptions,
    );
  }

  /** 按已确认覆盖范围原子替换自动停复牌来源，保留范围外与人工证据。 */
  replaceTradingInterruptionsInRangeBySourcesAtomically(params: {
    symbol: string;
    sources: readonly string[];
    byStartDate?: boolean;
    startDate: string;
    endDate: string;
    interruptions: readonly SecurityTradingInterruption[];
  }): void {
    replaceTradingInterruptionsInRangeBySourcesAtomicallyFrom(
      this.database,
      params,
    );
  }

  exportBackup(): BackupPayload {
    return this.database.transaction(() => exportBackupFrom(this.database, {
      getSettings: () => this.getSettings(),
      listStockUniverse: () => this.listStockUniverse(),
      listPendingDividends: () => this.listPendingDividends(),
      listTradingInterruptions: () => this.listTradingInterruptions(),
    }))();
  }

  /**
   * 用已校验的备份覆盖当前数据库。
   *
   * 参数类型 `ValidatedBackupPayload` 是 branded type，只有
   * `validateBackup()` 能产生。调用方必须先校验：
   *
   * ```ts
   * const validated = validateBackup(payload, version, fingerprint);
   * database.restoreBackup(validated);
   * ```
   *
   * TypeScript 会拒绝直接传入 `BackupPayload` 或 `unknown`，
   * 避免未校验的备份触发破坏性覆盖。
   */
  restoreBackup(backup: ValidatedBackupPayload, expectedRevision?: string): void {
    // 先取得写锁再复核，消除检查和覆盖事务之间的并发写入窗口。
    this.database.transaction(() => {
      if (expectedRevision !== undefined && this.backupRevision() !== expectedRevision) {
        throw new Error("保存安全备份期间本地数据库发生写入，请重试恢复");
      }
      restoreBackupFrom(this.database, backup);
    }).immediate();
  }
}
