import { AppError } from "../../shared/apiError";
import type {
  AppDiagnostics,
  AppSettings,
  BacktestExperiment,
  BacktestExperimentSummary,
  BacktestRequest,
  BacktestWorkspaceState,
  ConfirmPendingDividendInput,
  DataSourceHealthReport,
  IncomeCalendarQuery,
  IncomeCalendarView,
  LedgerEntry,
  LedgerEntryInput,
  LedgerImpactPreview,
  LedgerQuery,
  LedgerQueryResult,
  LedgerRecordView,
  MarketRefreshResult,
  PendingDividend,
  PendingDividendDiscoveryResult,
  PositionsOverview,
  SecurityTradingInterruption,
  SecurityTradingInterruptionView,
  SimpleBacktestResult,
  StockInfo,
} from "../../shared/contracts";
import { checkDataSourceHealth } from "../data/dataSourceHealth";
import { currentMarketDate } from "../domain/dateUtils";
import {
  confirmedClosuresInYear,
  marketCalendarDiagnostics,
} from "../domain/marketCalendar";
import type { LocalDatabase } from "../storage/database";
import { BacktestService } from "./backtestService";
import { CatalogService } from "./catalogService";
import { DividendService } from "./dividendService";
import { EvidenceService } from "./evidenceService";
import { LedgerService } from "./ledgerService";
import { LiveService } from "./liveService";

/**
 * 应用服务组合根。
 *
 * 本类只做依赖装配与方法转发：用例分别位于 catalog / backtest / live /
 * ledger / dividend / evidence 六个服务中，避免单个类同时承担目录、行情、
 * 回测、账本与证据管理。
 */
export class AppService {
  private readonly catalog: CatalogService;
  private readonly evidence: EvidenceService;
  private readonly ledger: LedgerService;
  private readonly dividends: DividendService;
  private readonly live: LiveService;
  private readonly backtest: BacktestService;

  constructor(private readonly database: LocalDatabase) {
    this.catalog = new CatalogService(database);
    this.evidence = new EvidenceService(database, this.catalog);
    this.ledger = new LedgerService(database, this.catalog);
    this.dividends = new DividendService(database, this.ledger);
    this.live = new LiveService(
      database,
      this.catalog,
      this.evidence,
      this.dividends,
    );
    this.backtest = new BacktestService(
      database,
      this.catalog,
      this.evidence,
    );
  }

  getDiagnostics(): AppDiagnostics {
    const currentYear = Number(currentMarketDate().slice(0, 4));
    return {
      schemaVersion: this.database.getSchemaVersion(),
      stockDirectory: this.database.getDirectoryProvenance("stock"),
      etfDirectory: this.database.getDirectoryProvenance("etf"),
      marketCalendars: marketCalendarDiagnostics(),
      currentYearClosures: confirmedClosuresInYear(currentYear),
    };
  }

  /** 显式联网检查固定数据源路由；不覆盖任何业务缓存。 */
  async checkDataSources(): Promise<DataSourceHealthReport> {
    return checkDataSourceHealth();
  }

  /** R1 费用与口径固定，设置页只读取，不接受运行时修改。 */
  getSettings(): AppSettings {
    return this.database.getSettings();
  }

  // ---- 证券目录 ----

  listAStocks(): Promise<StockInfo[]> {
    return this.catalog.listAStocks();
  }

  listEtfs(): Promise<StockInfo[]> {
    return this.catalog.listEtfs();
  }

  // ---- 历史回测 ----

  runBacktest(request: BacktestRequest): Promise<BacktestExperiment> {
    return this.backtest.runBacktest(request);
  }

  listBacktestExperiments(): BacktestExperimentSummary[] {
    return this.backtest.listBacktestExperiments();
  }

  getBacktestExperiment(experimentId: string): BacktestExperiment {
    return this.backtest.getBacktestExperiment(experimentId);
  }

  deleteBacktestExperiment(experimentId: string): void {
    this.backtest.deleteBacktestExperiment(experimentId);
  }

  getBacktestDetail(backtestId: string): SimpleBacktestResult {
    return this.backtest.getBacktestDetail(backtestId);
  }

  getBacktestWorkspace(): BacktestWorkspaceState | null {
    return this.backtest.getBacktestWorkspace();
  }

  saveBacktestWorkspace(state: BacktestWorkspaceState): void {
    this.backtest.saveBacktestWorkspace(state);
  }

  // ---- 实际投资 ----

  getPositionsOverview(): PositionsOverview {
    return this.live.getPositionsOverview();
  }

  refreshPositionsMarket(): Promise<MarketRefreshResult> {
    return this.live.refreshPositionsMarket();
  }

  getIncomeCalendar(query: IncomeCalendarQuery): Promise<IncomeCalendarView> {
    return this.live.getIncomeCalendar(query);
  }

  queryLedger(query: LedgerQuery): LedgerQueryResult {
    return this.ledger.query(query);
  }

  exportLedger(query: LedgerQuery): LedgerQueryResult {
    return this.ledger.export(query);
  }

  getLedgerRecord(entryId: string): LedgerRecordView {
    return this.ledger.getRecord(entryId);
  }

  addLedger(input: LedgerEntryInput): LedgerEntry {
    return this.ledger.add(input);
  }

  previewLedger(
    input: LedgerEntryInput,
    replacingEntryId?: string,
  ): LedgerImpactPreview {
    return this.ledger.preview(input, replacingEntryId);
  }

  correctLedger(entryId: string, input: LedgerEntryInput): LedgerEntry {
    return this.ledger.correct(entryId, input);
  }

  reverseLedger(entryId: string, reason: string): LedgerEntry {
    return this.ledger.reverse(entryId, reason);
  }

  // ---- 分红候选 ----

  discoverPendingDividends(): Promise<PendingDividendDiscoveryResult> {
    return this.dividends.discoverPendingDividends();
  }

  listPendingDividends(): PendingDividend[] {
    return this.dividends.listPendingDividends();
  }

  confirmPendingDividend(
    id: string,
    input: ConfirmPendingDividendInput,
  ): LedgerEntry {
    return this.dividends.confirmPendingDividend(id, input);
  }

  ignorePendingDividend(id: string): void {
    this.dividends.ignorePendingDividend(id);
  }

  // ---- 证券级停复牌证据 ----

  refreshTradingInterruptions(
    symbols: readonly string[],
    startDate: string,
    endDate: string,
  ): Promise<void> {
    return this.evidence.refreshTradingInterruptions(
      symbols,
      startDate,
      endDate,
    );
  }

  listTradingInterruptions(
    symbol?: string,
  ): SecurityTradingInterruptionView[] {
    return this.evidence.list(symbol);
  }

  addTradingInterruption(
    input: Omit<SecurityTradingInterruption, "fetchedAt"> & {
      fetchedAt?: string;
    },
  ): SecurityTradingInterruption {
    if (!input.symbol || !input.startDate || !input.endDate) {
      throw new AppError("VALIDATION", "停复牌证据必须填写证券代码与起止日期");
    }
    if (input.startDate > input.endDate) {
      throw new AppError("VALIDATION", "停复牌起始日不能晚于结束日");
    }
    return this.evidence.add(input);
  }

  deleteTradingInterruption(input: {
    symbol: string;
    startDate: string;
    endDate: string;
    reason: SecurityTradingInterruption["reason"];
  }): void {
    this.evidence.remove(input);
  }
}
