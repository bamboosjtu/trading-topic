import { randomUUID } from "node:crypto";
import { AppError } from "../../shared/apiError";
import type {
  AppDiagnostics,
  AppSettings,
  DataSourceHealthReport,
  BacktestExperiment,
  BacktestExperimentSummary,
  BacktestRequest,
  BacktestResult,
  ConfirmPendingDividendInput,
  LedgerEntry,
  LedgerEntryInput,
  LedgerImpactPreview,
  MarketDataIssue,
  PendingDividend,
  PendingDividendDiscoveryIssue,
  PendingDividendDiscoveryResult,
  SecurityTradingInterruption,
  SecurityTradingInterruptionView,
  SimpleBacktestResult,
  BacktestWorkspaceState,
  IncomeCalendarQuery,
  IncomeCalendarView,
  LedgerQuery,
  LedgerQueryResult,
  MarketDataCacheEntry,
  MarketRefreshResult,
  PositionsOverview,
  StockInfo,
  LedgerRecordView,
} from "../../shared/contracts";
import { buildBacktestStrategyKey } from "../../shared/backtestIdentity";
import {
  BACKTEST_CALIBER_VERSION,
  DATA_SOURCE_THROTTLE_MS,
  ETF_UNIVERSE_MIN_SIZE,
  LIVE_PRICE_REFRESH_LOOKBACK_MONTHS,
  STOCK_UNIVERSE_CACHE_MAX_AGE_MS,
  STOCK_UNIVERSE_MIN_SIZE,
} from "../../shared/constants";
import {
  fetchAStockUniverse,
  fetchDomesticEtfUniverse,
} from "../data/stockUniverse";
import { checkDataSourceHealth } from "../data/dataSourceHealth";
import { fetchVerifiedCorporateActions } from "../data/corporateActions";
import {
  AUTOMATIC_SUSPEND_SOURCES,
  BAIDU_SUSPEND_SOURCE,
  EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE,
  fetchEastmoneyFundAnnouncementSuspensions,
  fetchTradingSuspensions,
  isEtfSymbol,
} from "../data/tradingSuspensions";
import {
  fetchMarketAdjustedBars,
  fetchMarketPrices,
} from "../data/marketDataProvider";
import {
  assertBacktestRequest,
  backtestResultToSimpleResult,
  simulateBacktest,
} from "../domain/analysis";
import { discoverPendingDividends } from "../domain/dividendDiscovery";
import {
  assertLedgerReversal,
  previewLedgerMutation,
} from "../domain/ledgerCommands";
import { buildPositionsOverview } from "../domain/positionsView";
import { buildIncomeCalendar } from "../domain/incomeCalendar";
import {
  aggregateBacktestDataQuality,
  backtestDataQualityFromMarketEvidence,
} from "../domain/backtestDataQuality";
import {
  exportLedgerRecords,
  getLedgerRecordById,
  queryLedgerRecords,
} from "../domain/ledgerQuery";
import { LocalDatabase } from "../storage/database";
import {
  addDays,
  addMonths,
  currentMarketDate,
  monthEnd,
} from "../domain/dateUtils";
import {
  activeLedgerEntries,
  reduceLedger,
} from "../domain/ledgerReducer";
import {
  latestCompletedTradingDate,
  latestTradingDateInMonth,
  latestWeekdayCandidate,
  marketCalendarDiagnostics,
  type TradeDateContext,
} from "../domain/marketCalendar";
import {
  confirmedCoverageThrough,
  incomeCalendarPriceRanges,
  normalizeLivePriceRanges,
  type LivePriceRange,
} from "./livePriceRanges";

function isCompleteAStockUniverse(stocks: readonly StockInfo[]): boolean {
  return (
    stocks.length >= STOCK_UNIVERSE_MIN_SIZE &&
    stocks.every((item) => item.securityType !== "etf")
  );
}

/**
 * 将结构化问题列表格式化为可读字符串，供实盘行情 issues 和日志使用。
 */
function formatMarketIssues(issues: readonly MarketDataIssue[]): string[] {
  return issues.map((issue) =>
    issue.date ? `${issue.date} ${issue.message}` : issue.message,
  );
}

/**
 * P1-1：判断 error 级别问题是否落在请求区间内。
 * 无日期的 error 视为影响整个区间（保守阻断）。
 */
function hasErrorInRequestRange(
  issues: readonly MarketDataIssue[],
  startDate: string,
  endDate: string,
): boolean {
  return issues.some((issue) => {
    if (issue.severity !== "error") return false;
    if (!issue.date) return true;
    return issue.date >= startDate && issue.date <= endDate;
  });
}

/**
 * P1-2：筛选出请求区间内的 warning 级别问题，用于写入回测结果 warnings。
 * 无日期的 warning 视为通用问题，一并保留。
 */
function warningsInRequestRange(
  issues: readonly MarketDataIssue[],
  startDate: string,
  endDate: string,
): MarketDataIssue[] {
  return issues.filter((issue) => {
    if (issue.severity !== "warning") return false;
    if (!issue.date) return true;
    return issue.date >= startDate && issue.date <= endDate;
  });
}

/**
 * 单个回测标的的市场数据集合：行情、分红、K 线图数据及其来源。
 * 由 `fetchBacktestMarketData` 收集，供 `computeBacktestResults` 与
 * `persistBacktestExperiment` 复用。
 *
 * P1-1：前复权 K 线（chartData / chartProvenance / chartIssues）允许失败，
 * 失败时 chartData 标记为 error/unavailable，仍可继续回测。
 */
interface BacktestMarketDataBundle {
  symbol: string;
  name: string;
  prices: Awaited<ReturnType<typeof fetchMarketPrices>>;
  dividends: Awaited<ReturnType<typeof fetchVerifiedCorporateActions>>;
  chartData: BacktestResult["chartData"];
  chartProvenance:
    | Awaited<ReturnType<typeof fetchMarketAdjustedBars>>["provenance"]
    | undefined;
  /** 前复权 K 线的问题列表；errors 不阻断回测但写入 warnings。 */
  chartIssues: MarketDataIssue[];
  /** 本次行情完整性检查使用的证券级停复牌证据；用于结果 provenance。 */
  interruptions: SecurityTradingInterruption[];
}

function isCompleteEtfUniverse(stocks: readonly StockInfo[]): boolean {
  return (
    stocks.length >= ETF_UNIVERSE_MIN_SIZE &&
    stocks.every((item) => item.securityType === "etf")
  );
}

function isFreshUniverseSnapshot(
  rows: ReadonlyArray<StockInfo & { fetchedAt?: string }>,
): boolean {
  const fetchedAt = rows[0]?.fetchedAt;
  return (
    fetchedAt !== undefined &&
    Number.isFinite(Date.parse(fetchedAt)) &&
    Date.now() - Date.parse(fetchedAt) < STOCK_UNIVERSE_CACHE_MAX_AGE_MS
  );
}

export class AppService {
  constructor(private readonly database: LocalDatabase) {}

  getDiagnostics(): AppDiagnostics {
    return {
      schemaVersion: this.database.getSchemaVersion(),
      stockDirectory: this.database.getDirectoryProvenance("stock"),
      etfDirectory: this.database.getDirectoryProvenance("etf"),
      marketCalendars: marketCalendarDiagnostics(),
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

  async listAStocks(): Promise<StockInfo[]> {
    const cached = this.database
      .listStockUniverse()
      .filter((item) => item.securityType !== "etf");
    const cachedIsComplete = isCompleteAStockUniverse(cached);
    if (cachedIsComplete && isFreshUniverseSnapshot(cached)) return cached;

    try {
      const response = await fetchAStockUniverse();
      if (!isCompleteAStockUniverse(response.rows)) {
        throw new Error(
          `A 股目录不完整：仅返回 ${response.rows.length} 个标的`,
        );
      }
      this.database.replaceStockUniverseType(
        response.rows,
        "stock",
        response,
      );
      this.database.log(
        "info",
        `已刷新 A 股代码表：${response.rows.length} 个标的`,
      );
      return response.rows;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (cachedIsComplete) {
        this.database.log(
          "warn",
          `刷新 A 股代码表失败，使用上次完整快照：${message}`,
        );
        return cached;
      }
      this.database.log(
        "error",
        `加载 A 股代码表失败，且没有可用的完整快照：${message}`,
      );
      throw new Error(`无法加载完整的 A 股代码表：${message}`);
    }
  }

  async listEtfs(): Promise<StockInfo[]> {
    const cachedEtfs = this.database
      .listStockUniverse()
      .filter((item) => item.securityType === "etf");
    const cachedIsComplete = isCompleteEtfUniverse(cachedEtfs);
    if (cachedIsComplete && isFreshUniverseSnapshot(cachedEtfs)) {
      return cachedEtfs;
    }
    try {
      const response = await fetchDomesticEtfUniverse();
      if (!isCompleteEtfUniverse(response.rows)) {
        throw new Error(
          `境内 ETF 目录不完整：仅返回 ${response.rows.length} 个标的`,
        );
      }
      this.database.replaceStockUniverseType(
        response.rows,
        "etf",
        response,
      );
      this.database.log(
        "info",
        `已刷新境内 ETF 代码表：${response.rows.length} 个标的；实际来源 ${response.source}${
          response.fallbackUsed
            ? `；新浪失败：${response.fallbackReason ?? "未知原因"}`
            : ""
        }`,
      );
      return response.rows;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (cachedIsComplete) {
        this.database.log(
          "warn",
          `刷新境内 ETF 代码表失败，使用上次完整快照：${message}`,
        );
        return cachedEtfs;
      }
      this.database.log(
        "error",
        `加载境内 ETF 代码表失败，且没有可用的完整快照：${message}`,
      );
      throw new Error(`无法加载完整的境内 ETF 代码表：${message}`);
    }
  }

  async runBacktest(request: BacktestRequest): Promise<BacktestExperiment> {
    const canonicalRequest = this.validateBacktestRequest(request);
    const marketData = await this.fetchBacktestMarketData(canonicalRequest);
    const experimentId = randomUUID();
    const createdAt = new Date().toISOString();
    const { results, dataCutoff } = await this.computeBacktestResults(
      canonicalRequest,
      marketData,
      experimentId,
      createdAt,
    );
    return this.persistBacktestExperiment(
      canonicalRequest,
      experimentId,
      createdAt,
      results,
      dataCutoff,
      marketData,
    );
  }

  /** 校验回测请求的口径版本与领域规则；标的身份由刷新后的股票与 ETF 目录确认。 */
  private validateBacktestRequest(request: BacktestRequest): BacktestRequest {
    const canonicalRequest: BacktestRequest = {
      ...request,
      caliberVersion: request.caliberVersion ?? BACKTEST_CALIBER_VERSION,
    };
    if (canonicalRequest.caliberVersion !== BACKTEST_CALIBER_VERSION) {
      throw new Error("回测请求的计算口径版本与当前应用不一致");
    }
    assertBacktestRequest(canonicalRequest);
    return canonicalRequest;
  }

  /**
   * 串行获取每个标的的不复权行情、前复权 K 线和分红事件，校验尾部完整性。
   * 标的之间留出节流窗口，避免数据源限流。
   *
   * P1-1：不复权价格用于严格回测证据，失败或不完整必须终止；
   * 前复权 K 线只用于图表浏览，失败或尾部不完整时降级为 error / unavailable
   * 并写入 warnings，不阻断回测。
   */
  private async fetchBacktestMarketData(
    canonicalRequest: BacktestRequest,
  ): Promise<BacktestMarketDataBundle[]> {
    const cachedBySymbol = new Map(
      this.localStockUniverse().map((instrument) => [
        instrument.symbol,
        instrument,
      ]),
    );
    const requestedTypes = new Set(
      canonicalRequest.symbols
        .map((symbol) => cachedBySymbol.get(symbol)?.securityType)
        .filter((value): value is StockInfo["securityType"] => Boolean(value)),
    );
    const hasUnknownType = canonicalRequest.symbols.some(
      (symbol) => !cachedBySymbol.has(symbol),
    );
    const directoryGroups = hasUnknownType || requestedTypes.size !== 1
      ? await Promise.all([this.listAStocks(), this.listEtfs()])
      : requestedTypes.has("etf")
        ? [await this.listEtfs()]
        : [await this.listAStocks()];
    const instrumentMap = new Map(
      directoryGroups.flat().map((instrument) => [
        instrument.symbol,
        instrument,
      ]),
    );
    // 自动获取停牌证据，避免合法停牌被误判为行情缺失
    await this.refreshTradingInterruptions(
      canonicalRequest.symbols,
      canonicalRequest.startDate,
      canonicalRequest.endDate,
    );
    for (const symbol of canonicalRequest.symbols) {
      const instrument = instrumentMap.get(symbol);
      if (!instrument) {
        throw new Error(`回测标的 ${symbol} 不在当前 A 股或境内 ETF 官方校验目录中`);
      }
    }
    const marketData: BacktestMarketDataBundle[] = [];
    for (const [index, symbol] of canonicalRequest.symbols.entries()) {
      // P1-1 修订：传入上市日期，让完整性检查区分新上市证券的预期前置缺口
      // 与接口截断。listingDate 缺省时按"无上市日证据"处理（不阻断）。
      const listingDate = instrumentMap.get(symbol)?.listingDate;
      // P1：加载证券级停复牌证据，让完整性检查排除"交易所开市但该证券停牌"
      // 的合法缺口，避免把停牌误判为行情缺失。
      const interruptions = this.database.listTradingInterruptionsInRange(
        symbol,
        canonicalRequest.startDate,
        canonicalRequest.endDate,
      );
      // P1-1：不复权价格与前复权 K 线使用不同失败策略。
      // - 不复权价格失败或不完整 → 阻断回测
      // - 前复权 K 线失败或不完整 → 回测继续，chartData 降级
      const [pricesSettled, adjustedBarsSettled] = await Promise.allSettled([
        fetchMarketPrices(
          symbol,
          canonicalRequest.startDate,
          canonicalRequest.endDate,
          listingDate,
          interruptions,
        ),
        fetchMarketAdjustedBars(
          symbol,
          canonicalRequest.startDate,
          canonicalRequest.endDate,
          listingDate,
          interruptions,
        ),
      ]);
      if (pricesSettled.status === "rejected") {
        throw pricesSettled.reason instanceof Error
          ? pricesSettled.reason
          : new Error(String(pricesSettled.reason));
      }
      const prices = pricesSettled.value;
      if (prices.tailStatus === "incomplete") {
        throw new Error(
          `${symbol} 严格回测行情尾部不完整：${formatMarketIssues(prices.issues).join("；") || `仅更新至 ${prices.dataCutoff ?? "未知日期"}`}`,
        );
      }
      // P1-1：不复权价格用于严格回测，请求范围内存在 error 级别问题必须停止。
      if (
        hasErrorInRequestRange(
          prices.issues,
          canonicalRequest.startDate,
          canonicalRequest.endDate,
        )
      ) {
        const errors = formatMarketIssues(
          prices.issues.filter(
            (issue) => issue.severity === "error",
          ),
        ).join("；");
        throw new Error(
          `${symbol} 严格回测行情存在数据质量问题，拒绝继续：${errors}`,
        );
      }
      // P1-1：前复权 K 线失败或尾部不完整时降级，不阻断回测。
      let chartData: BacktestResult["chartData"];
      let chartProvenance:
        | Awaited<ReturnType<typeof fetchMarketAdjustedBars>>["provenance"]
        | undefined;
      let chartIssues: MarketDataIssue[] = [];
      if (adjustedBarsSettled.status === "fulfilled") {
        const adjustedBars = adjustedBarsSettled.value;
        chartProvenance = adjustedBars.provenance;
        chartIssues = adjustedBars.issues;
        if (adjustedBars.tailStatus === "incomplete") {
          // P1-1：前复权 K 线尾部不完整属于图表降级，不阻断回测。
          chartIssues = [
            ...chartIssues,
            {
              type: "gap",
              severity: "warning",
              message: `${symbol} 前复权 K 线尾部不完整，仅更新至 ${adjustedBars.dataCutoff ?? "未知日期"}；图表降级展示`,
            },
          ];
          chartData = {
            status: "unavailable",
            reason: `前复权 K 线尾部不完整，仅更新至 ${adjustedBars.dataCutoff ?? "未知日期"}`,
          };
        } else {
          chartData = { status: "ready", data: adjustedBars.rows };
        }
      } else {
        const reason =
          adjustedBarsSettled.reason instanceof Error
            ? adjustedBarsSettled.reason.message
            : String(adjustedBarsSettled.reason);
        chartData = {
          status: "error",
          message: `前复权 K 线获取失败：${reason}`,
        };
        chartIssues = [
          {
            type: "gap",
            severity: "warning",
            message: `${symbol} 前复权 K 线获取失败：${reason}`,
          },
        ];
      }
      // 东财属于补充源，严格串行；多标的之间留出节流窗口。
      if (index > 0) {
        await new Promise((resolve) =>
          setTimeout(resolve, DATA_SOURCE_THROTTLE_MS),
        );
      }
      const securityType = instrumentMap.get(symbol)!.securityType;
      const dividends = await fetchVerifiedCorporateActions(
        symbol,
        securityType,
        canonicalRequest.startDate,
        canonicalRequest.endDate,
      );
      marketData.push({
        symbol,
        name: instrumentMap.get(symbol)?.name ?? symbol,
        prices,
        dividends,
        chartData,
        chartProvenance,
        chartIssues,
        interruptions,
      });
    }
    return marketData;
  }

  /**
   * 计算多标的的共同数据截止日，逐标的执行回测模拟，生成配股警告与
   * 多标的起始日不一致警告。每个标的计算前让出事件循环，避免阻塞 IPC。
   */
  private async computeBacktestResults(
    canonicalRequest: BacktestRequest,
    marketData: BacktestMarketDataBundle[],
    experimentId: string,
    createdAt: string,
  ): Promise<{ results: BacktestResult[]; dataCutoff: string }> {
    const names = new Map(marketData.map(({ symbol, name }) => [symbol, name]));
    const dataCutoff = marketData
      .map(({ prices }) => prices.provenance.dataCutoff)
      .filter((date): date is string => Boolean(date))
      .sort()[0];
    if (
      marketData.some(({ prices }) => prices.provenance.dataCutoff === null)
    ) {
      throw new Error("至少一个回测标的没有取得正式交易日行情");
    }
    if (!dataCutoff) throw new Error("回测试验没有共同的数据截止时间");
    const effectiveRequest: BacktestRequest = {
      ...canonicalRequest,
      endDate:
        dataCutoff < canonicalRequest.endDate
          ? dataCutoff
          : canonicalRequest.endDate,
    };
    const results: BacktestResult[] = [];
    for (const { symbol, prices, dividends, chartData, chartProvenance, chartIssues, interruptions } of marketData) {
      // 在每个标的的同步回测计算之前让出事件循环，避免多标的串行计算
      // 长时间阻塞主进程 IPC 队列。
      await new Promise((resolve) => setImmediate(resolve));
      if (!prices.provenance.dataCutoff) {
        throw new Error(`${symbol} 没有可用于回测的正式行情截止日`);
      }
      const priceProvenance = {
        ...prices.provenance,
        dataCutoff: prices.provenance.dataCutoff,
      };
      const chartSource =
        chartProvenance?.dataCutoff
          ? [
              {
                ...chartProvenance,
                dataCutoff: chartProvenance.dataCutoff,
              },
            ]
          : [];
      const result = simulateBacktest(
        effectiveRequest,
        symbol,
        names.get(symbol) ?? symbol,
        prices.rows,
        dividends.rows,
        [
          priceProvenance,
          dividends.provenance,
          ...chartSource,
        ],
        { id: experimentId, createdAt },
      );
      // 实验保留用户原始请求；共同截止时间单独由 experiment 记录。
      result.requestedStartDate = canonicalRequest.startDate;
      result.requestedEndDate = canonicalRequest.endDate;
      result.rangeYears = canonicalRequest.rangeYears;
      result.strategyKey = buildBacktestStrategyKey(
        canonicalRequest,
        symbol,
      );
      for (const action of dividends.reportedActions) {
        if (
          action.exDate < result.actualStartDate ||
          action.exDate > dataCutoff
        ) {
          continue;
        }
        result.warnings.push(
          `配股事件（除权日 ${action.exDate}，每 10 股可配 ${action.ratioPer10} 股，认购价 ${action.subscriptionPrice.toFixed(2)} 元）：R1 假设不参与且不追加资金；不复权行情中的除权后市场价格变化仍计入收益与回撤。`,
        );
      }
      result.chartData =
        chartData.status === "ready"
          ? {
              status: "ready",
              data: chartData.data.filter(
                (bar) => bar.date <= dataCutoff,
              ),
            }
          : chartData;
      // P1-1：前复权 K 线问题不阻断回测，但必须写入 warnings 以便审计。
      for (const issue of chartIssues) {
        result.warnings.push(
          `前复权 K 线${issue.severity === "error" ? "数据质量" : "完整性"}问题：${issue.message}`,
        );
      }
      // P1-2：不复权行情的 warning 级别问题（如正式日历年度中缺失交易日）
      // 不阻断回测，但必须写入 result.warnings，避免实验结果和备份中没有任何提示。
      for (const issue of warningsInRequestRange(
        prices.issues,
        effectiveRequest.startDate,
        effectiveRequest.endDate,
      )) {
        result.warnings.push(`回测行情完整性问题：${issue.message}`);
      }
      // P1：保存本次回测使用过的证券级停复牌证据，便于以后复现为什么
      // 某些交易日没有价格（属于"交易所开市但该证券停牌"的合法缺口）。
      result.interruptionsUsed = interruptions;
      result.dataQuality = backtestDataQualityFromMarketEvidence(
        prices.issues,
        prices.officialCalendarYears,
        prices.uncoveredCalendarYears,
      );
      results.push(result);
    }
    const actualStartDates = new Set(
      results.map((result) => result.actualStartDate),
    );
    if (results.length > 1 && actualStartDates.size > 1) {
      const starts = results
        .map((result) => `${result.symbol} ${result.actualStartDate}`)
        .join("、");
      const warning = `多标的实际起始日期不一致（${starts}），本次结果属于非严格同区间比较。`;
      for (const result of results) result.warnings.push(warning);
    }
    return { results, dataCutoff };
  }

  /**
   * 将实验与本次获取的回测证据缓存一次性提交。任一标的数据、计算或
   * 实验写入失败时全部回滚，不留下无对应成功实验的证据快照。
   */
  private persistBacktestExperiment(
    canonicalRequest: BacktestRequest,
    experimentId: string,
    createdAt: string,
    results: BacktestResult[],
    dataCutoff: string,
    marketData: BacktestMarketDataBundle[],
  ): BacktestExperiment {
    const dataQuality = aggregateBacktestDataQuality(
      results.map((result) => result.dataQuality),
    );
    const experiment: BacktestExperiment = {
      experimentId,
      createdAt,
      request: canonicalRequest,
      results,
      dataCutoff,
      caliberVersion: BACKTEST_CALIBER_VERSION,
      status: "completed",
      dataQuality,
    };
    this.database.saveBacktestExperimentWithMarketData(
      experiment,
      marketData.map(({ symbol, prices, dividends }) => ({
        symbol,
        prices: prices.rows,
        dividends: dividends.rows,
        provenance: prices.provenance,
      })),
    );
    this.database.log(
      "info",
      `完成回测试验 ${experimentId}：${canonicalRequest.symbols.join(",")} ${canonicalRequest.startDate}..${canonicalRequest.endDate}`,
    );
    return experiment;
  }

  listBacktestExperiments(): BacktestExperimentSummary[] {
    return this.database.listBacktestExperiments();
  }

  getBacktestExperiment(experimentId: string): BacktestExperiment {
    const experiment = this.database.getBacktestExperiment(experimentId);
    if (!experiment) throw new AppError("NOT_FOUND", "找不到回测试验");
    return experiment;
  }

  deleteBacktestExperiment(experimentId: string): void {
    if (!this.database.getBacktestExperiment(experimentId)) {
      throw new AppError("NOT_FOUND", "找不到需要删除的回测试验");
    }
    this.database.deleteBacktestExperiment(experimentId);
    this.database.log("info", `已删除回测试验 ${experimentId}`);
  }

  getBacktestDetail(backtestId: string): SimpleBacktestResult {
    const result = this.database.getBacktest(backtestId);
    if (!result) throw new AppError("NOT_FOUND", "找不到回测结果");
    return backtestResultToSimpleResult(result);
  }

  getBacktestWorkspace(): BacktestWorkspaceState | null {
    return this.database.getBacktestWorkspace();
  }

  saveBacktestWorkspace(state: BacktestWorkspaceState): void {
    this.database.saveBacktestWorkspace(state);
  }

  private localStockUniverse(): StockInfo[] {
    return this.database.listStockUniverse();
  }

  private liveDataSnapshot(entries?: LedgerEntry[]): {
    entries: LedgerEntry[];
    prices: ReturnType<LocalDatabase["listLiveMarketPrices"]>;
    coverage: ReturnType<LocalDatabase["listLiveMarketCoverage"]>;
  } {
    const loaded = entries ?? this.database.listLedger();
    const { effective } = activeLedgerEntries(loaded, currentMarketDate());
    const symbols = [
      ...new Set(effective.flatMap((entry) => entry.symbol ?? [])),
    ];
    return {
      entries: loaded,
      prices: this.database.listLiveMarketPrices(symbols),
      // P1-1：读取覆盖记录，使 buildPositionsOverview 能感知 partial 状态。
      coverage: this.database.listLiveMarketCoverage(symbols),
    };
  }

  private missingLivePriceRanges(
    requested: readonly LivePriceRange[],
  ): LivePriceRange[] {
    return requested.flatMap((range) => {
      const coverage = this.database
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

  private tradeDateContext(symbol?: string): TradeDateContext | undefined {
    if (!symbol) return undefined;
    return {
      knownTradingDates: this.database
        .listLiveMarketPrices([symbol])
        .map((row) => row.date),
    };
  }

  private completedMarketDate(now = new Date()): string {
    const knownTradingDate = latestCompletedTradingDate(
      now,
      this.database.listLiveMarketDates(),
    );
    const requestCandidate = latestWeekdayCandidate(now);
    // 本地日历可能尚未包含刚收盘的交易日；候选日只决定请求上界，
    // 最终截止仍以供应商返回并通过校验的正式日线为准。
    return knownTradingDate && knownTradingDate > requestCandidate
      ? knownTradingDate
      : requestCandidate;
  }

  private async fetchLivePriceRanges(
    ranges: readonly LivePriceRange[],
  ): Promise<{ issues: string[] }> {
    // P1-3：按证券合并重叠或相邻区间，避免同日清仓再买入产生价格行冲突。
    const normalized = normalizeLivePriceRanges(ranges);
    const snapshots: MarketDataCacheEntry[] = [];
    const issues: string[] = [];
    // P1-1 修订：用上市日期区分新上市证券的预期前置缺口与接口截断。
    const stockLookup = new Map(
      this.localStockUniverse().map((stock) => [stock.symbol, stock.listingDate]),
    );
    for (const range of this.missingLivePriceRanges(normalized)) {
      try {
        // P1：加载该区间内的证券级停复牌证据，让完整性检查排除合法停牌缺口。
        const interruptions = this.database.listTradingInterruptionsInRange(
          range.symbol,
          range.startDate,
          range.endDate,
        );
        const response = await fetchMarketPrices(
          range.symbol,
          range.startDate,
          range.endDate,
          stockLookup.get(range.symbol),
          interruptions,
        );
        // P1-3：检测请求区间内的 error 级别行情问题。
        // 即使尾部完整，只要请求范围内存在 error（如被丢弃的非法 OHLCV 行），
        // 覆盖标记为 partial，confirmedCoverageThrough 返回首个错误日期前的截止日，
        // missingLivePriceRanges 后续会重新请求错误日期之后的区间。
        const errorIssuesInRange = response.issues.filter(
          (issue) =>
            issue.severity === "error" &&
            (!issue.date ||
              (issue.date >= range.startDate && issue.date <= range.endDate)),
        );
        const hasError = errorIssuesInRange.length > 0;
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
                // P2-1：持久化 error 级别问题列表，用于审计和读模型。
                issues: errorIssuesInRange,
              }
            : {}),
        });
        if (response.tailStatus === "incomplete") {
          issues.push(
            `${range.symbol} ${range.startDate}..${range.endDate} 行情尾部不完整：${
              formatMarketIssues(response.issues).join("；") ||
              `仅更新至 ${response.dataCutoff ?? "暂无可用日期"}`
            }`,
          );
        }
        if (hasError) {
          const errorIssues = response.issues.filter(
            (issue) => issue.severity === "error",
          );
          issues.push(
            `${range.symbol} ${range.startDate}..${range.endDate} 行情存在 error 级别问题，覆盖标记为 partial：${formatMarketIssues(errorIssues).join("；")}`,
          );
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        issues.push(
          `${range.symbol} ${range.startDate}..${range.endDate} 行情补齐失败：${message}`,
        );
      }
    }
    if (snapshots.length) {
      this.database.saveLiveMarketPriceSnapshots(snapshots);
    }
    for (const issue of issues) this.database.log("warn", issue);
    return { issues };
  }

  getPositionsOverview(): PositionsOverview {
    const snapshot = this.liveDataSnapshot();
    const factAsOfDate = currentMarketDate();
    const valuationCutoff = this.completedMarketDate();
    return buildPositionsOverview(
      snapshot.entries,
      snapshot.prices,
      this.localStockUniverse(),
      { factAsOfDate, valuationCutoff },
      // P1-1：传入覆盖记录，使读模型能感知 partial 状态。
      snapshot.coverage,
    );
  }

  /**
   * 自动获取并存储证券级停复牌证据。
   *
   * P1-2：刷新顺序修正为"先 fetch+parse+结构校验，再原子替换"。
   * 旧实现"先 delete 再 insert"会在解析失败、字段变化、网络抖动等情况下
   * 删除已有证据却不写入新数据，让一个原本可运行的历史回测在刷新后
   * 突然失败。
   *
   * 当前实现按证券逐一抓取东方财富历史停牌事件，主源失败后整段切换到百度
   * 独立备用源。完整分页、事件正文和覆盖校验都成功后，才在已确认覆盖范围内
   * 原子替换自动证据；范围外历史与人工公告证据保持不变。
   *
   * API 失败或结构错误时记录 warn 日志并跳过该 symbol，不阻断行情刷新
   * 主流程——完整性检查会按"无停牌证据"处理。但已存在的旧证据保留，
   * 不会被清空。
   */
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

    // 股票停牌证据：东财个股日历主源 + 百度备用（主备路由）
    if (stockSymbols.length) {
      try {
        const result = await fetchTradingSuspensions(
          stockSymbols,
          startDate,
          endDate,
        );
        const sourcesToReplace = result.fallbackUsed
          ? [BAIDU_SUSPEND_SOURCE]
          : AUTOMATIC_SUSPEND_SOURCES;
        for (const symbol of stockSymbols) {
          const interruptions = result.rows.filter(
            (row) => row.symbol === symbol,
          );
          this.database.replaceTradingInterruptionsInRangeBySourcesAtomically({
            symbol,
            sources: sourcesToReplace,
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
    const endDate = this.completedMarketDate();
    const startDate = addMonths(
      endDate,
      -LIVE_PRICE_REFRESH_LOOKBACK_MONTHS,
    );
    // 自动获取停牌证据和分红候选——不阻断行情刷新主流程
    await this.refreshTradingInterruptions(symbols, startDate, endDate);
    await this.discoverPendingDividends().catch((error) => {
      this.database.log(
        "warn",
        `分红候选自动发现失败：${error instanceof Error ? error.message : String(error)}`,
      );
    });
    const requested = symbols.map((symbol) => ({
      symbol,
      startDate,
      endDate,
    }));
    const missing = this.missingLivePriceRanges(requested);
    const snapshots: MarketDataCacheEntry[] = [];
    const fetchIssues: string[] = [];
    let hasDataQualityError = false;
    // P1-1 修订：用上市日期区分新上市证券的预期前置缺口与接口截断。
    const stockLookup = new Map(
      this.localStockUniverse().map((stock) => [stock.symbol, stock.listingDate]),
    );
    for (const range of missing) {
      // P1：加载该区间内的证券级停复牌证据，让完整性检查排除合法停牌缺口。
      const interruptions = this.database.listTradingInterruptionsInRange(
        range.symbol,
        range.startDate,
        range.endDate,
      );
      const response = await fetchMarketPrices(
        range.symbol,
        range.startDate,
        range.endDate,
        stockLookup.get(range.symbol),
        interruptions,
      );
      // P1-3：检测请求区间内的 error 级别行情问题，标记覆盖为 partial。
      const errorIssuesInRange = response.issues.filter(
        (issue) =>
          issue.severity === "error" &&
          (!issue.date ||
            (issue.date >= range.startDate && issue.date <= range.endDate)),
      );
      const hasError = errorIssuesInRange.length > 0;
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
              // P2-1：持久化 error 级别问题列表，用于审计和读模型。
              issues: errorIssuesInRange,
            }
          : {}),
      });
      if (response.tailStatus === "incomplete") {
        fetchIssues.push(
          `${range.symbol} 行情尾部不完整：${
            formatMarketIssues(response.issues).join("；") ||
            `仅更新至 ${response.dataCutoff ?? "暂无可用日期"}`
          }`,
        );
      }
      // P1-1：error 级别问题即使尾部完整也标记数据质量降级。
      if (hasError) {
        hasDataQualityError = true;
        fetchIssues.push(
          `${range.symbol} 行情数据质量问题：${formatMarketIssues(errorIssuesInRange).join("；")}`,
        );
      }
    }
    // 持仓刷新仍保持全成功后统一写入，避免半成功估值。
    this.database.saveLiveMarketPriceSnapshots(snapshots);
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
    // P1-2：tailStatus 只取决于最新正式交易日是否有价格，不因内部坏行降级。
    // missingLivePriceRanges 对 partial 覆盖会返回首个错误日期之后的缺失区间，
    // 但只要 endDate 本身有价格（所有标的），tail 就是 complete。
    // 内部数据质量问题通过 qualityStatus = partial 表达，与 tailStatus 独立。
    const tailMissingDueToClosure = this.missingLivePriceRanges(
      symbols.map((symbol) => ({
        symbol,
        startDate: endDate,
        endDate,
      })),
    );
    const hasEndPriceForAll = symbols.every(
      (symbol) => latestBySymbol.get(symbol) === endDate,
    );
    const tailComplete = tailMissingDueToClosure.length === 0 || hasEndPriceForAll;
    const overview = this.getPositionsOverview();
    const refreshIssue = tailComplete
      ? null
      : `行情仅更新至 ${actualCutoff ?? "暂无可用日期"}，请求截止 ${endDate} 的尾部尚未确认完整`;
    const issues = [
      ...fetchIssues,
      ...(refreshIssue ? [refreshIssue] : []),
    ];
    // P1-1：尾部完整但存在 error 级别数据质量问题时，仍需标记 partial。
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

  queryLedger(query: LedgerQuery): LedgerQueryResult {
    const entries = this.database.listLedger();
    let integrityError: string | null = null;
    try {
      reduceLedger(entries, currentMarketDate());
    } catch (error) {
      integrityError = error instanceof Error ? error.message : String(error);
    }
    return queryLedgerRecords(
      entries,
      this.localStockUniverse(),
      query,
      integrityError,
    );
  }

  /**
   * 导出场景下一次性返回全量匹配流水，避免 `ledger:export` 在 IPC 层
   * 逐页调用 `queryLedger` 导致 `listLedger` 与完整性校验被重复执行。
   */
  exportLedger(query: LedgerQuery): LedgerQueryResult {
    const entries = this.database.listLedger();
    let integrityError: string | null = null;
    try {
      reduceLedger(entries, currentMarketDate());
    } catch (error) {
      integrityError = error instanceof Error ? error.message : String(error);
    }
    return exportLedgerRecords(
      entries,
      this.localStockUniverse(),
      query,
      integrityError,
    );
  }

  getLedgerRecord(entryId: string): LedgerRecordView {
    const row = getLedgerRecordById(
      this.database.listLedger(),
      this.localStockUniverse(),
      entryId,
    );
    if (!row) throw new AppError("NOT_FOUND", "关联流水不存在或已无法读取");
    return row;
  }

  async getIncomeCalendar(
    query: IncomeCalendarQuery,
  ): Promise<IncomeCalendarView> {
    const requestedMonthEnd =
      query.month === currentMarketDate().slice(0, 7)
        ? this.completedMarketDate()
        : monthEnd(query.month);
    const entries = this.database.listLedger();
    const coverage = incomeCalendarPriceRanges(
      entries,
      query,
      requestedMonthEnd,
    );
    const { issues } = await this.fetchLivePriceRanges(coverage);
    const snapshot = this.liveDataSnapshot(entries);
    const actualMonthCutoff =
      latestTradingDateInMonth(
        query.month,
        this.database.listLiveMarketDates(),
      ) ??
      (query.month === currentMarketDate().slice(0, 7)
        ? latestCompletedTradingDate(
            new Date(),
            this.database.listLiveMarketDates(),
          )
        : null);
    const factAsOfDate = [
      monthEnd(query.month),
      currentMarketDate(),
    ].sort()[0];
    // P1-2 + P1-3：将持久化覆盖记录整体传入 buildIncomeCalendar，
    // 由其在 selectedSymbols + 持仓区间 + 月份范围内统一过滤。
    return buildIncomeCalendar(
      snapshot.entries,
      snapshot.prices,
      this.localStockUniverse(),
      query,
      issues,
      { factAsOfDate, valuationCutoff: actualMonthCutoff },
      snapshot.coverage,
    );
  }

  addLedger(input: LedgerEntryInput): LedgerEntry {
    const preview = this.previewLedger(input);
    const entry: LedgerEntry = {
      ...preview.normalizedInput,
      id: randomUUID(),
      recordedAt: new Date().toISOString(),
      currency: "CNY",
      source: "user",
    };
    this.database.addLedger(entry);
    this.database.log("info", `新增流水：${entry.type} ${entry.businessDate}`);
    return entry;
  }

  previewLedger(
    input: LedgerEntryInput,
    replacingEntryId?: string,
  ): LedgerImpactPreview {
    return previewLedgerMutation(
      this.database.listLedger(),
      input,
      replacingEntryId,
      currentMarketDate(),
      this.tradeDateContext(input.symbol),
    );
  }

  correctLedger(entryId: string, input: LedgerEntryInput): LedgerEntry {
    const entries = this.database.listLedger();
    const target = entries.find((entry) => entry.id === entryId);
    if (!target) throw new Error("找不到需要修正的原流水");
    const preview = previewLedgerMutation(
      entries,
      input,
      entryId,
      currentMarketDate(),
      this.tradeDateContext(input.symbol),
    );
    const recordedAt = new Date().toISOString();
    const reversal: LedgerEntry = {
      id: randomUUID(),
      type: "adjustment",
      businessDate: target.businessDate,
      recordedAt,
      correctedAt: recordedAt,
      currency: "CNY",
      source: "system",
      reversesEntryId: entryId,
      note: "追加修正：撤销原记录影响",
    };
    const replacement: LedgerEntry = {
      ...preview.normalizedInput,
      id: randomUUID(),
      recordedAt: new Date(Date.parse(recordedAt) + 1).toISOString(),
      correctedAt: recordedAt,
      currency: "CNY",
      source: "user",
      correctsEntryId: entryId,
    };
    // 最终随机 ID 与时间戳写入前再次验证完整审计图，
    // 避免预览对象与实际持久化对象之间出现口径漂移。
    reduceLedger([...entries, reversal, replacement], currentMarketDate());
    this.database.addLedgerEntries([reversal, replacement]);
    this.database.log(
      "info",
      `追加修正流水：${replacement.type} ${replacement.businessDate}`,
    );
    return replacement;
  }

  reverseLedger(entryId: string, reason: string): LedgerEntry {
    const entries = this.database.listLedger();
    assertLedgerReversal(entries, entryId);
    const target = entries.find((item) => item.id === entryId)!;
    const correctedAt = new Date().toISOString();
    const entry: LedgerEntry = {
      id: randomUUID(),
      type: "adjustment",
      businessDate: target.businessDate,
      recordedAt: correctedAt,
      correctedAt,
      currency: "CNY",
      source: "system",
      note: (reason ?? "").trim() || "用户发起冲正",
      reversesEntryId: entryId,
    };
    this.database.addLedger(entry);
    this.database.log("info", `已冲正流水：${entryId}`);
    return entry;
  }

  /** P1：自动发现待确认分红候选项 */
  async discoverPendingDividends(): Promise<PendingDividendDiscoveryResult> {
    const entries = this.database.listLedger();
    const stocks = this.database.listStockUniverse();
    const stockLookup = new Map(stocks.map((s) => [s.symbol, s]));

    // Get unique symbols from ledger entries
    const symbols = new Set(
      entries.filter((e) => e.symbol).map((e) => e.symbol!),
    );
    if (!symbols.size) {
      return {
        discovered: 0,
        checked: 0,
        skipped: 0,
        failed: 0,
        issues: [],
        total: 0,
        candidates: [],
      };
    }

    // P2：按标的分别计算最早持仓日，避免为 2026 年才建仓的标的拉取 2020 年起的公司行动。
    // 取该标的首笔 ledger 业务日期作为下界。
    const earliestHoldingDateBySymbol = new Map<string, string>();
    for (const entry of entries) {
      if (!entry.symbol) continue;
      const prev = earliestHoldingDateBySymbol.get(entry.symbol);
      if (!prev || entry.businessDate < prev) {
        earliestHoldingDateBySymbol.set(entry.symbol, entry.businessDate);
      }
    }

    // Fetch corporate actions for each symbol
    const corporateActions = new Map<
      string,
      { dividends: Awaited<ReturnType<typeof fetchVerifiedCorporateActions>>["rows"]; fetchedAt: string }
    >();
    const endDate = currentMarketDate();
    const issues: PendingDividendDiscoveryIssue[] = [];
    let failed = 0;
    let checked = 0;

    for (const symbol of symbols) {
      const earliest = earliestHoldingDateBySymbol.get(symbol);
      if (!earliest) {
        // 无持仓的标的不参与检查
        continue;
      }
      checked += 1;
      try {
        const result = await fetchVerifiedCorporateActions(
          symbol,
          stockLookup.get(symbol)?.securityType ?? "stock",
          earliest,
          endDate,
        );
        if (result.rows.length) {
          corporateActions.set(symbol, {
            dividends: result.rows,
            fetchedAt: result.provenance.fetchedAt,
          });
        }
      } catch (error) {
        // P2：不再静默吞掉错误，记录失败原因返回给 UI。
        failed += 1;
        issues.push({
          symbol,
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }

    // Build existing keys
    const existingPending = this.database.listPendingDividends();
    const existingPendingKeys = new Set(
      existingPending.map((p) => `${p.symbol}:${p.recordDate}`),
    );
    const existingDividendKeys = new Set(
      entries
        .filter((e) => e.type === "dividend" && e.symbol && e.recordDate)
        .map((e) => `${e.symbol}:${e.recordDate}`),
    );

    const candidates = discoverPendingDividends({
      entries,
      stockLookup,
      corporateActions,
      existingPendingKeys,
      existingDividendKeys,
    });

    for (const candidate of candidates) {
      this.database.insertPendingDividend(candidate);
    }

    return {
      discovered: candidates.length,
      checked,
      skipped: symbols.size - checked,
      failed,
      issues,
      total: existingPending.length + candidates.length,
      candidates,
    };
  }

  /** 列出所有待确认分红 */
  listPendingDividends(): PendingDividend[] {
    return this.database.listPendingDividends();
  }

  /** 确认待确认分红，创建正式 dividend 流水 */
  confirmPendingDividend(
    id: string,
    input: ConfirmPendingDividendInput,
  ): LedgerEntry {
    const pending = this.database.getPendingDividend(id);
    if (!pending) throw new AppError("NOT_FOUND", "待确认分红不存在");
    if (pending.status !== "pending") {
      throw new AppError("CONFLICT", `待确认分红状态为 ${pending.status}，无法确认`);
    }

    // P1：业务日期必须是实际到账日。不能默认用 exDate 代替。
    // 没有任何到账日证据时拒绝确认，要求用户填写。
    // P1-4：用户填写的实际到账日优先于公告到账日。
    // 旧实现 pending.paymentDate ?? input.actualPaymentDate 会忽略用户修改，
    // 与界面"实际到账日"含义相反。
    const dividendDate = input.actualPaymentDate ?? pending.paymentDate;
    if (!dividendDate) {
      throw new Error(
        "缺少分红到账日：候选未公告到账日且用户未填写实际到账日，不能默认用除权日代替",
      );
    }
    // 校验：到账日不能早于除权日，不能晚于当前交易日
    if (pending.exDate && dividendDate < pending.exDate) {
      throw new Error(
        `分红到账日 ${dividendDate} 不能早于除权日 ${pending.exDate}`,
      );
    }
    const today = currentMarketDate();
    if (dividendDate > today) {
      throw new Error(
        `分红到账日 ${dividendDate} 不能晚于当前交易日 ${today}`,
      );
    }

    const amount = input.actualAmount ?? pending.expectedAmount;

    const preview = this.previewLedger({
      type: "dividend",
      businessDate: dividendDate,
      symbol: pending.symbol,
      securityType: pending.securityType,
      instrumentName: pending.instrumentName,
      amount,
      perShare: pending.perShare,
      recordDate: pending.recordDate,
      note: "来源：公司行动数据推算（确认到账）",
    });
    const dividendEntry: LedgerEntry = {
      ...preview.normalizedInput,
      id: randomUUID(),
      recordedAt: new Date().toISOString(),
      currency: "CNY",
      source: "user",
    };
    this.database.confirmPendingDividendAtomically({
      pendingId: id,
      dividendEntry,
      actualAmount: amount,
    });
    this.database.log(
      "info",
      `确认分红到账：${pending.symbol} ${dividendDate}`,
    );
    return dividendEntry;
  }

  /** 忽略待确认分红 */
  ignorePendingDividend(id: string): void {
    const pending = this.database.getPendingDividend(id);
    if (!pending) throw new AppError("NOT_FOUND", "待确认分红不存在");
    if (pending.status !== "pending") {
      throw new AppError("CONFLICT", `待确认分红状态为 ${pending.status}，无法忽略`);
    }
    this.database.updatePendingDividendStatus(id, "ignored");
  }

  /** P1：列出全部证券级停复牌证据，可选按 symbol 过滤。 */
  listTradingInterruptions(
    symbol?: string,
  ): SecurityTradingInterruptionView[] {
    const names = new Map(
      this.localStockUniverse().map((instrument) => [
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

  /** P1：手工录入停复牌证据。 */
  addTradingInterruption(
    input: Omit<SecurityTradingInterruption, "fetchedAt"> & {
      fetchedAt?: string;
    },
  ): SecurityTradingInterruption {
    if (!input.symbol) throw new Error("停复牌证据必须填写证券代码");
    if (!input.startDate || !input.endDate) {
      throw new Error("停复牌证据必须填写起止日期");
    }
    if (input.startDate > input.endDate) {
      throw new Error("停复牌起始日不能晚于结束日");
    }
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

  /** P1：删除停复牌证据。 */
  deleteTradingInterruption(input: {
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
