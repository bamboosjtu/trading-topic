import { assertOfficialEndYear } from "../domain/marketCalendar";
import { randomUUID } from "node:crypto";
import { AppError } from "../../shared/apiError";
import { buildBacktestStrategyKey } from "../../shared/backtestIdentity";
import {
  BACKTEST_CALIBER_VERSION,
  DATA_SOURCE_THROTTLE_MS,
} from "../../shared/constants";
import type {
  BacktestExperiment,
  BacktestExperimentSummary,
  BacktestRequest,
  BacktestResult,
  BacktestWorkspaceState,
  MarketDataIssue,
  SecurityTradingInterruption,
  SimpleBacktestResult,
  StockInfo,
} from "../../shared/contracts";
import { fetchVerifiedCorporateActions } from "../data/corporateActions";
import {
  fetchMarketAdjustedBars,
  fetchMarketPrices,
} from "../data/marketDataProvider";
import {
  assertBacktestRequest,
  backtestResultToSimpleResult,
  simulateBacktest,
} from "../domain/analysis";
import {
  aggregateBacktestDataQuality,
  backtestDataQualityFromMarketEvidence,
} from "../domain/backtestDataQuality";
import type { LocalDatabase } from "../storage/database";
import type { CatalogService } from "./catalogService";
import type { EvidenceService } from "./evidenceService";

function formatMarketIssues(issues: readonly MarketDataIssue[]): string[] {
  return issues.map((issue) =>
    issue.date ? `${issue.date} ${issue.message}` : issue.message,
  );
}

/** 判断 error 级别问题是否落在请求区间内；无日期的 error 视为影响整个区间。 */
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

/** 筛选请求区间内的 warning 问题；无日期的 warning 视为通用问题一并保留。 */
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
 *
 * 前复权 K 线（chartData / chartProvenance / chartIssues）允许失败，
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
  chartIssues: MarketDataIssue[];
  /** 本次行情完整性检查使用的证券级停复牌证据；用于结果 provenance。 */
  interruptions: SecurityTradingInterruption[];
}

/**
 * 回测用例：请求校验、数据获取、指标计算与不可变实验持久化。
 *
 * 严格回测与实盘共用同一份行情门禁，但失败策略不同：不复权价格不完整
 * 直接终止；前复权 K 线失败只降级图表。
 */
export class BacktestService {
  constructor(
    private readonly database: LocalDatabase,
    private readonly catalog: CatalogService,
    private readonly evidence: EvidenceService,
  ) {}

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

  listBacktestExperiments(): BacktestExperimentSummary[] {
    return this.database.listBacktestExperiments();
  }

  getBacktestExperiment(experimentId: string): BacktestExperiment {
    const experiment = this.database.getBacktestExperiment(experimentId);
    if (!experiment) {
      throw new AppError("NOT_FOUND", "找不到回测试验");
    }
    // 旧版会在所有现金流同日时记录二分区间的中点。只修正展示与导出投影。
    for (const result of experiment.results) {
      if (result.actualStartDate === result.actualEndDate ||
          result.transactions[0]?.date === result.actualEndDate) {
        result.metrics.xirr = null;
      }
    }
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
    if (!result) {
      throw new AppError("NOT_FOUND", "找不到回测结果");
    }
    return backtestResultToSimpleResult(result);
  }

  getBacktestWorkspace(): BacktestWorkspaceState | null {
    return this.database.getBacktestWorkspace();
  }

  saveBacktestWorkspace(state: BacktestWorkspaceState): void {
    this.database.saveBacktestWorkspace(state);
  }

  /** 校验回测请求的口径版本与领域规则；标的身份由刷新后的股票与 ETF 目录确认。 */
  private validateBacktestRequest(request: BacktestRequest): BacktestRequest {
    const canonicalRequest: BacktestRequest = {
      ...request,
      caliberVersion: request.caliberVersion ?? BACKTEST_CALIBER_VERSION,
    };
    if (canonicalRequest.caliberVersion !== BACKTEST_CALIBER_VERSION) {
      throw new AppError(
        "VALIDATION",
        "回测请求的计算口径版本与当前应用不一致",
      );
    }
    assertBacktestRequest(canonicalRequest);
    assertOfficialEndYear(canonicalRequest.endDate);
    return canonicalRequest;
  }

  /**
   * 串行获取每个标的的不复权行情、前复权 K 线和分红事件，校验尾部完整性。
   * 标的之间留出节流窗口，避免数据源限流。
   */
  private async fetchBacktestMarketData(
    canonicalRequest: BacktestRequest,
  ): Promise<BacktestMarketDataBundle[]> {
    const cachedBySymbol = new Map(
      this.catalog.localStockUniverse().map((instrument) => [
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
      ? await Promise.all([
          this.catalog.listAStocks(),
          this.catalog.listEtfs(),
        ])
      : requestedTypes.has("etf")
        ? [await this.catalog.listEtfs()]
        : [await this.catalog.listAStocks()];
    const instrumentMap = new Map(
      directoryGroups.flat().map((instrument) => [
        instrument.symbol,
        instrument,
      ]),
    );
    // 自动获取停牌证据，避免合法停牌被误判为行情缺失
    await this.evidence.refreshTradingInterruptions(
      canonicalRequest.symbols,
      canonicalRequest.startDate,
      canonicalRequest.endDate,
    );
    for (const symbol of canonicalRequest.symbols) {
      const instrument = instrumentMap.get(symbol);
      if (!instrument) {
        throw new AppError(
          "VALIDATION",
          `回测标的 ${symbol} 不在当前 A 股或境内 ETF 官方校验目录中`,
        );
      }
    }
    const marketData: BacktestMarketDataBundle[] = [];
    for (const [index, symbol] of canonicalRequest.symbols.entries()) {
      // listingDate 缺省时按"无上市日证据"处理（不阻断），
      // 让完整性检查区分新上市证券的预期前置缺口与接口截断。
      const listingDate = instrumentMap.get(symbol)?.listingDate;
      // 证券级停复牌证据用于排除"交易所开市但该证券停牌"的合法缺口。
      const interruptions = this.database.listTradingInterruptionsInRange(
        symbol,
        canonicalRequest.startDate,
        canonicalRequest.endDate,
      );
      // 不复权价格失败或不完整 → 阻断回测；前复权 K 线失败 → 回测继续。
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
        throw new AppError(
          "DATA_QUALITY",
          `${symbol} 严格回测行情尾部不完整：${formatMarketIssues(prices.issues).join("；") || `仅更新至 ${prices.dataCutoff ?? "未知日期"}`}`,
        );
      }
      if (
        hasErrorInRequestRange(
          prices.issues,
          canonicalRequest.startDate,
          canonicalRequest.endDate,
        )
      ) {
        const errors = formatMarketIssues(
          prices.issues.filter((issue) => issue.severity === "error"),
        ).join("；");
        throw new AppError(
          "DATA_QUALITY",
          `${symbol} 严格回测行情存在数据质量问题，拒绝继续：${errors}`,
        );
      }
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
      // 公司行动源属于补充源，严格串行；多标的之间留出节流窗口。
      if (index > 0) {
        await new Promise((resolve) =>
          setTimeout(resolve, DATA_SOURCE_THROTTLE_MS),
        );
      }
      const instrument = instrumentMap.get(symbol);
      if (!instrument) {
        throw new AppError("NOT_FOUND", `回测标的 ${symbol} 不在证券目录中`);
      }
      const dividends = await fetchVerifiedCorporateActions(
        symbol,
        instrument.securityType,
        canonicalRequest.startDate,
        canonicalRequest.endDate,
      );
      marketData.push({
        symbol,
        name: instrument.name,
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
      throw new AppError(
        "DATA_QUALITY",
        "至少一个回测标的没有取得正式交易日行情",
      );
    }
    if (!dataCutoff) {
      throw new AppError("DATA_QUALITY", "回测试验没有共同的数据截止时间");
    }
    const effectiveRequest: BacktestRequest = {
      ...canonicalRequest,
      endDate:
        dataCutoff < canonicalRequest.endDate
          ? dataCutoff
          : canonicalRequest.endDate,
    };
    const results: BacktestResult[] = [];
    for (const {
      symbol,
      prices,
      dividends,
      chartData,
      chartProvenance,
      chartIssues,
      interruptions,
    } of marketData) {
      // 每个标的的同步计算之前让出事件循环，避免多标的串行阻塞 IPC 队列。
      await new Promise((resolve) => setImmediate(resolve));
      if (!prices.provenance.dataCutoff) {
        throw new AppError(
          "DATA_QUALITY",
          `${symbol} 没有可用于回测的正式行情截止日`,
        );
      }
      const priceProvenance = {
        ...prices.provenance,
        dataCutoff: prices.provenance.dataCutoff,
      };
      const chartSource = chartProvenance?.dataCutoff
        ? [
            {
              ...chartProvenance,
              dataCutoff: chartProvenance.dataCutoff,
            },
          ]
        : [];
      const computed = simulateBacktest(
        effectiveRequest,
        symbol,
        names.get(symbol) ?? symbol,
        prices.rows,
        dividends.rows,
        [priceProvenance, dividends.provenance, ...chartSource],
        { id: experimentId, createdAt },
      );
      // 停复牌证据与数据质量等级由本层注入：领域函数不再伪造默认值。
      const result: BacktestResult = {
        ...computed,
        interruptionsUsed: interruptions,
        dataQuality: backtestDataQualityFromMarketEvidence(
          prices.issues,
          prices.officialCalendarYears,
          prices.uncoveredCalendarYears,
        ),
      };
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
          `配股事件（登记日 ${action.recordDate}，除权日 ${action.exDate}，每 10 股可配 ${action.ratioPer10} 股，认购价 ${action.subscriptionPrice.toFixed(2)} 元）：R1 假设不参与且不追加资金；不复权行情中的除权后市场价格变化仍计入收益与回撤。`,
        );
      }
      result.chartData =
        chartData.status === "ready"
          ? {
              status: "ready",
              data: chartData.data.filter((bar) => bar.date <= dataCutoff),
            }
          : chartData;
      // 前复权 K 线问题不阻断回测，但必须写入 warnings 以便审计。
      for (const issue of chartIssues) {
        result.warnings.push(
          `前复权 K 线${issue.severity === "error" ? "数据质量" : "完整性"}问题：${issue.message}`,
        );
      }
      // 不复权行情的 warning 级别问题不阻断回测，但必须写入 result.warnings。
      for (const issue of warningsInRequestRange(
        prices.issues,
        effectiveRequest.startDate,
        effectiveRequest.endDate,
      )) {
        result.warnings.push(`回测行情完整性问题：${issue.message}`);
      }
      // 保存本次回测使用过的证券级停复牌证据在构造 result 时完成，
      // 这里只补充行情 warning 与图表范围。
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
}
