import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  BacktestRequest,
  MarketDataProvenance,
  MarketFetchResult,
  PendingDividend,
  StockInfo,
} from "../../shared/contracts";
import {
  BACKTEST_CALIBER_VERSION,
  ETF_UNIVERSE_MIN_SIZE,
  STOCK_UNIVERSE_MIN_SIZE,
} from "../../shared/constants";
import {
  fetchAStockUniverse,
  fetchDomesticEtfUniverse,
} from "../data/stockUniverse";
import { fetchVerifiedCorporateActions } from "../data/corporateActions";
import {
  BAIDU_SUSPEND_SOURCE,
  EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE,
  EASTMONEY_SUSPEND_SOURCE,
  LEGACY_EASTMONEY_SUSPEND_SOURCE,
  fetchEastmoneyFundAnnouncementSuspensions,
  fetchTradingSuspensions,
  isEtfSymbol,
} from "../data/tradingSuspensions";
import {
  fetchMarketAdjustedBars,
  fetchMarketPrices,
} from "../data/marketDataProvider";
import { LocalDatabase } from "../storage/database";
import { validateBackup } from "../domain/backupValidation";
import { AppService } from "./appService";
import { simulateBacktest } from "../domain/analysis";
import { strictBacktestDataQuality } from "../domain/backtestDataQuality";

vi.mock("../data/stockUniverse", () => ({
  fetchAStockUniverse: vi.fn(),
  fetchDomesticEtfUniverse: vi.fn(),
}));
vi.mock("../data/corporateActions", () => ({
  fetchVerifiedCorporateActions: vi.fn(),
}));
vi.mock("../data/tradingSuspensions", () => ({
  EASTMONEY_SUSPEND_SOURCE:
    "eastmoney_datacenter_RPT_STOCKCALENDAR_event_023",
  LEGACY_EASTMONEY_SUSPEND_SOURCE:
    "eastmoney_datacenter_RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
  EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE:
    "eastmoney_fund_announcement_suspend",
  BAIDU_SUSPEND_SOURCE: "baidu_financecalendar_notify_suspend",
  fetchSuspensionBackup: vi.fn(),
  AUTOMATIC_SUSPEND_SOURCES: [
    "eastmoney_datacenter_RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
    "eastmoney_datacenter_RPT_STOCKCALENDAR_event_023",
    "eastmoney_fund_announcement_suspend",
    "baidu_financecalendar_notify_suspend",
  ],
  isEtfSymbol: vi.fn(
    (symbol: string): boolean => {
      const prefixes = [
        "159",
        "510",
        "511",
        "512",
        "513",
        "514",
        "515",
        "516",
        "517",
        "518",
        "520",
        "561",
        "562",
        "563",
        "588",
      ];
      return (
        /^\d{6}$/.test(symbol) &&
        prefixes.some((prefix) => symbol.startsWith(prefix))
      );
    },
  ),
  fetchTradingSuspensions: vi.fn(
    async (_symbols: readonly string[], startDate: string, endDate: string) => ({
      rows: [],
      source: "东方财富停复牌",
      sourceKey:
        "eastmoney_datacenter_RPT_STOCKCALENDAR_event_023",
      fetchedAt: "2026-08-08T00:00:00.000Z",
      coverageStart: startDate,
      coverageEnd: endDate,
      partialCoverage: false,
      unresolvedOpenIntervals: 0,
      primarySource:
        "eastmoney_datacenter_RPT_STOCKCALENDAR_event_023",
      fallbackUsed: false,
    }),
  ),
  fetchEastmoneyFundAnnouncementSuspensions: vi.fn(
    async (_symbols: readonly string[], startDate: string, endDate: string) => ({
      rows: [],
      source: "东方财富基金公告（ETF 停牌事件）",
      sourceKey: "eastmoney_fund_announcement_suspend",
      fetchedAt: "2026-08-08T00:00:00.000Z",
      coverageStart: startDate,
      coverageEnd: endDate,
      partialCoverage: false,
      unresolvedOpenIntervals: 0,
    }),
  ),
}));
vi.mock("../data/marketDataProvider", () => ({
  fetchMarketAdjustedBars: vi.fn(),
  fetchMarketPrices: vi.fn(),
}));
const fetchUnadjustedPrices = fetchMarketPrices;
const fetchAdjustedBars = fetchMarketAdjustedBars;

const temporaryDirectories: string[] = [];
const openDatabases: LocalDatabase[] = [];

afterEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
  for (const database of openDatabases.splice(0)) database.close();
  for (const directory of temporaryDirectories.splice(0)) {
    rmSync(directory, { recursive: true, force: true });
  }
});

async function serviceWithDatabase(): Promise<{
  service: AppService;
  database: LocalDatabase;
}> {
  const directory = mkdtempSync(join(tmpdir(), "stock-income-service-"));
  temporaryDirectories.push(directory);
  const database = await LocalDatabase.open(join(directory, "app.sqlite"));
  openDatabases.push(database);
  return { service: new AppService(database), database };
}

function completeStockUniverse(overrides: StockInfo[] = []): StockInfo[] {
  const stocks: StockInfo[] = Array.from({ length: STOCK_UNIVERSE_MIN_SIZE }, (_, index) => ({
    symbol: String(600000 + index),
    name: `沪市股票${index}`,
    securityType: "stock" as const,
  }));
  stocks.push(
    ...Array.from({ length: ETF_UNIVERSE_MIN_SIZE }, (_, index) => ({
      symbol: String(510000 + index),
      name: `ETF示例${index}`,
      securityType: "etf" as const,
    })),
  );
  const unique = new Map(stocks.map((stock) => [stock.symbol, stock]));
  for (const stock of overrides) unique.set(stock.symbol, stock);
  return [...unique.values()];
}

function seedStockUniverse(
  database: LocalDatabase,
  stocks: StockInfo[],
  source: string,
  fetchedAt: string,
): void {
  for (const securityType of ["stock", "etf"] as const) {
    const rows = stocks.filter((stock) => stock.securityType === securityType);
    if (!rows.length) continue;
    database.replaceStockUniverseType(rows, securityType, {
      source,
      primarySource: source,
      fallbackUsed: false,
      fetchedAt,
    });
  }
}

function completeMarketResponse<
  T extends { date: string },
  P extends MarketDataProvenance,
>(
  response: { rows: T[]; provenance: P },
): MarketFetchResult<T, P> {
  return {
    ...response,
    requestedThrough:
      response.provenance.dataCutoff ?? response.rows.at(-1)?.date ?? "",
    dataCutoff: response.provenance.dataCutoff,
    tailStatus: "complete" as const,
    issues: [],
    officialCalendarYears: [],
    uncoveredCalendarYears: [],
  };
}

describe("AppService 停复牌自动同步", () => {
  it("按请求范围批量抓取，主源恢复后清理范围内旧备用证据并保留人工证据", async () => {
    const { service, database } = await serviceWithDatabase();
    database.insertTradingInterruptions([
      {
        symbol: "601088",
        startDate: "2025-06-01",
        endDate: "2025-06-05",
        reason: "suspension",
        source: LEGACY_EASTMONEY_SUSPEND_SOURCE,
        fetchedAt: "2025-06-06T00:00:00Z",
      },
      {
        symbol: "601088",
        startDate: "2025-08-05",
        endDate: "2025-08-07",
        reason: "suspension",
        source: LEGACY_EASTMONEY_SUSPEND_SOURCE,
        fetchedAt: "2025-08-08T00:00:00Z",
      },
      {
        symbol: "601088",
        startDate: "2025-08-10",
        endDate: "2025-08-12",
        reason: "suspension",
        source: BAIDU_SUSPEND_SOURCE,
        fetchedAt: "2025-08-13T00:00:00Z",
      },
      {
        symbol: "601088",
        startDate: "2025-08-20",
        endDate: "2025-08-21",
        reason: "suspension",
        source: "manual/company-announcement",
        fetchedAt: "2025-08-22T00:00:00Z",
      },
    ]);
    vi.mocked(fetchTradingSuspensions).mockResolvedValueOnce({
      rows: [
        {
          symbol: "601088",
          startDate: "2025-08-04",
          endDate: "2025-08-15",
          reason: "suspension",
          source: EASTMONEY_SUSPEND_SOURCE,
          fetchedAt: "2025-09-01T00:00:00Z",
        },
      ],
      source: "东方财富停复牌",
      sourceKey: EASTMONEY_SUSPEND_SOURCE,
      fetchedAt: "2025-09-01T00:00:00Z",
      coverageStart: "2025-08-01",
      coverageEnd: "2025-08-31",
      partialCoverage: false,
      unresolvedOpenIntervals: 0,
      primarySource: EASTMONEY_SUSPEND_SOURCE,
      fallbackUsed: false,
    });

    await service.refreshTradingInterruptions(
      ["601088", "300750"],
      "2025-08-01",
      "2025-08-31",
    );

    expect(fetchTradingSuspensions).toHaveBeenCalledWith(
      ["601088", "300750"],
      "2025-08-01",
      "2025-08-31",
    );
    expect(database.listTradingInterruptionsBySymbol("601088")).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          startDate: "2025-06-01",
          source: LEGACY_EASTMONEY_SUSPEND_SOURCE,
        }),
        expect.objectContaining({
          startDate: "2025-08-04",
          source: EASTMONEY_SUSPEND_SOURCE,
        }),
        expect.objectContaining({
          startDate: "2025-08-20",
          source: "manual/company-announcement",
        }),
      ]),
    );
    expect(
      database
        .listTradingInterruptionsBySymbol("601088")
        .some((row) => row.source === BAIDU_SUSPEND_SOURCE),
    ).toBe(false);
    expect(
      database
        .listTradingInterruptionsBySymbol("601088")
        .some(
          (row) =>
            row.source === LEGACY_EASTMONEY_SUSPEND_SOURCE &&
            row.startDate === "2025-08-05",
        ),
    ).toBe(false);
  });

  it("按证券类型分流：股票走个股日历，ETF 走基金公告源", async () => {
    const { service } = await serviceWithDatabase();
    vi.mocked(fetchTradingSuspensions).mockClear();
    vi.mocked(fetchEastmoneyFundAnnouncementSuspensions).mockClear();
    vi.mocked(fetchEastmoneyFundAnnouncementSuspensions).mockResolvedValueOnce({
      rows: [
        {
          symbol: "159211",
          startDate: "2026-08-03",
          endDate: "2026-08-03",
          reason: "suspension",
          source: EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE,
          fetchedAt: "2026-08-04T00:00:00Z",
        },
      ],
      source: "东方财富基金公告（ETF 停牌事件）",
      sourceKey: EASTMONEY_FUND_ANNOUNCEMENT_SUSPEND_SOURCE,
      fetchedAt: "2026-08-04T00:00:00Z",
      coverageStart: "2026-08-01",
      coverageEnd: "2026-08-06",
      partialCoverage: false,
      unresolvedOpenIntervals: 0,
    });

    await service.refreshTradingInterruptions(
      ["601088", "159211"],
      "2026-08-01",
      "2026-08-06",
    );

    // 股票分流：只有 601088 走个股日历主备路由
    expect(fetchTradingSuspensions).toHaveBeenCalledWith(
      ["601088"],
      "2026-08-01",
      "2026-08-06",
    );
    expect(fetchTradingSuspensions).toHaveBeenCalledTimes(1);
    // ETF 分流：只有 159211 走基金公告源
    expect(fetchEastmoneyFundAnnouncementSuspensions).toHaveBeenCalledWith(
      ["159211"],
      "2026-08-01",
      "2026-08-06",
    );
    expect(fetchEastmoneyFundAnnouncementSuspensions).toHaveBeenCalledTimes(1);
    // 路由判定函数被调用（验证 isEtfSymbol 是分流入口）
    expect(isEtfSymbol).toHaveBeenCalled();
  });

  it("只有 ETF 标的时不调用股票停牌主备路由", async () => {
    const { service } = await serviceWithDatabase();
    vi.mocked(fetchTradingSuspensions).mockClear();
    vi.mocked(fetchEastmoneyFundAnnouncementSuspensions).mockClear();

    await service.refreshTradingInterruptions(
      ["159211", "510300"],
      "2026-08-01",
      "2026-08-06",
    );

    expect(fetchTradingSuspensions).not.toHaveBeenCalled();
    expect(fetchEastmoneyFundAnnouncementSuspensions).toHaveBeenCalledWith(
      ["159211", "510300"],
      "2026-08-01",
      "2026-08-06",
    );
  });

  it("只有股票标的不调用 ETF 基金公告源", async () => {
    const { service } = await serviceWithDatabase();
    vi.mocked(fetchTradingSuspensions).mockClear();
    vi.mocked(fetchEastmoneyFundAnnouncementSuspensions).mockClear();

    await service.refreshTradingInterruptions(
      ["601088", "300750"],
      "2026-08-01",
      "2026-08-06",
    );

    expect(fetchTradingSuspensions).toHaveBeenCalledWith(
      ["601088", "300750"],
      "2026-08-01",
      "2026-08-06",
    );
    expect(fetchEastmoneyFundAnnouncementSuspensions).not.toHaveBeenCalled();
  });
});

describe("AppService 停复牌展示", () => {
  it("用本地证券目录补充名称且不污染持久化事实", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      [{ symbol: "601857", name: "中国石油", securityType: "stock" }],
      "official-exchanges",
      "2026-08-08T00:00:00Z",
    );
    database.insertTradingInterruption({
      symbol: "601857",
      startDate: "2013-09-09",
      endDate: "2013-09-09",
      reason: "suspension",
      source: EASTMONEY_SUSPEND_SOURCE,
      fetchedAt: "2026-08-08T00:00:00Z",
    });

    expect(service.listTradingInterruptions()).toEqual([
      expect.objectContaining({
        symbol: "601857",
        securityName: "中国石油",
      }),
    ]);
    expect(database.listTradingInterruptions()[0]).not.toHaveProperty(
      "securityName",
    );
  });
});

describe("AppService 股票目录", () => {
  it("七天内直接使用完整 A 股 SQLite 快照，不重复联网", async () => {
    const { service, database } = await serviceWithDatabase();
    const snapshot = completeStockUniverse([
      { symbol: "000001", name: "平安银行", securityType: "stock" },
    ]);
    seedStockUniverse(database,
      snapshot,
      "cached",
      new Date().toISOString(),
    );

    const result = await service.listAStocks();
    expect(result).toHaveLength(STOCK_UNIVERSE_MIN_SIZE + 1);
    expect(result.find((stock) => stock.symbol === "000001")).toMatchObject({
      name: "平安银行",
      source: "cached",
      fetchedAt: expect.any(String),
    });
    expect(fetchAStockUniverse).not.toHaveBeenCalled();
    expect(fetchDomesticEtfUniverse).not.toHaveBeenCalled();
  });

  it("不把新鲜的 7 条旧缓存当成全 A 股目录，并立即重新拉取", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      Array.from({ length: 7 }, (_, index) => ({
        symbol: String(601000 + index),
        name: `旧银行股${index}`,
        securityType: "stock" as const,
      })),
      "legacy-fallback",
      new Date().toISOString(),
    );
    const refreshed = completeStockUniverse([
      { symbol: "000001", name: "平安银行", securityType: "stock" },
    ]).filter((item) => item.securityType !== "etf");
    vi.mocked(fetchAStockUniverse).mockResolvedValue({
      rows: refreshed,
      source: "official-exchanges",
      primarySource: "official-exchanges",
      fallbackUsed: false,
      fetchedAt: "2026-07-26T00:00:00Z",
    });

    const result = await service.listAStocks();

    expect(fetchAStockUniverse).toHaveBeenCalledOnce();
    expect(result).toHaveLength(refreshed.length);
    expect(database.listStockUniverse()).toHaveLength(refreshed.length);
  });

  it("刷新失败时回退到上次成功的全市场快照", async () => {
    const { service, database } = await serviceWithDatabase();
    const snapshot = completeStockUniverse([
      { symbol: "601398", name: "工商银行", securityType: "stock" },
    ]);
    seedStockUniverse(database,
      snapshot,
      "cached",
      "2020-01-01T00:00:00Z",
    );
    vi.mocked(fetchAStockUniverse).mockRejectedValue(
      new Error("network unavailable"),
    );

    const result = await service.listAStocks();
    expect(result).toHaveLength(
      snapshot.filter((item) => item.securityType !== "etf").length,
    );
    expect(result.find((stock) => stock.symbol === "601398")).toMatchObject({
      name: "工商银行",
      source: "cached",
      fetchedAt: "2020-01-01T00:00:00Z",
    });
  });

  it("没有完整快照且刷新失败时明确报错，不回退到 7 只银行股", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      [{ symbol: "601398", name: "工商银行", securityType: "stock" }],
      "legacy-fallback",
      new Date().toISOString(),
    );
    vi.mocked(fetchAStockUniverse).mockRejectedValue(
      new Error("network unavailable"),
    );

    await expect(service.listAStocks()).rejects.toThrow(
      "无法加载完整的 A 股代码表",
    );
  });

  it("ETF 数据源故障不阻断 A 股目录和历史回测用例", async () => {
    const { service } = await serviceWithDatabase();
    const stocks = completeStockUniverse().filter(
      (item) => item.securityType !== "etf",
    );
    vi.mocked(fetchAStockUniverse).mockResolvedValue({
      rows: stocks,
      source: "official-exchanges",
      primarySource: "official-exchanges",
      fallbackUsed: false,
      fetchedAt: "2026-07-29T00:00:00Z",
    });
    vi.mocked(fetchDomesticEtfUniverse).mockRejectedValue(
      new Error("ETF source unavailable"),
    );

    await expect(service.listAStocks()).resolves.toHaveLength(
      stocks.length,
    );
    expect(fetchDomesticEtfUniverse).not.toHaveBeenCalled();
  });
});

describe("AppService 回测试验", () => {
  it("旧单日实验的列表、详情和导出共用缺值口径，原始快照可审计", async () => {
    const { service, database } = await serviceWithDatabase();
    const date = "2024-03-04";
    const request = { symbols: ["601398"], startDate: date, endDate: date, monthlyAmount: 1000, buyDay: 4 };
    const computed = simulateBacktest(request, "601398", "工商银行", [{ date, close: 10 }], [], []);
    computed.metrics.xirr = 0.00005;
    const dataQuality = strictBacktestDataQuality();
    database.saveBacktestExperimentWithMarketData({
      experimentId: computed.experimentId, createdAt: computed.createdAt, request, dataCutoff: date,
      caliberVersion: BACKTEST_CALIBER_VERSION, status: "completed", dataQuality,
      results: [{ ...computed, interruptionsUsed: [], dataQuality }],
    }, []);
    expect(service.listBacktestExperiments()[0].bestXirr).toBeNull();
    expect(service.getBacktestExperiment(computed.experimentId).results[0].metrics.xirr).toBeNull();
    expect(database.exportBackup().backtestExperiments[0].results[0].metrics.xirr).toBe(0.00005);
  });
  it("每次运行返回并保存新的不可变实验", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      completeStockUniverse([
      { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(completeMarketResponse({
      rows: [
        { date: "2024-01-02", close: 5 },
        { date: "2024-02-01", close: 5.2 },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-02-01",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchAdjustedBars).mockResolvedValue(completeMarketResponse({
      rows: [
        {
          date: "2024-01-02",
          open: 4.9,
          high: 5.1,
          low: 4.8,
          close: 5,
          volume: 1000,
          adjustment: "qfq",
        },
        {
          date: "2024-02-01",
          open: 5,
          high: 5.3,
          low: 4.9,
          close: 5.2,
          volume: 1200,
          adjustment: "qfq",
        },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-02-01",
        adjustment: "qfq",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchVerifiedCorporateActions).mockResolvedValue({
      rows: [],
      reportedActions: [],
      provenance: {
        source: "test-action",
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-02-01",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    });
    const request = {
      symbols: ["601398"],
      startDate: "2024-01-01",
      endDate: "2024-02-01",
      monthlyAmount: 3000,
      buyDay: 1,
    };

    const first = await service.runBacktest(request);
    vi.mocked(fetchAdjustedBars).mockRejectedValueOnce(new Error("前复权源暂时不可用"));
    const second = await service.runBacktest(request);
    const degraded = service.getBacktestExperiment(second.experimentId);
    expect(degraded.status).toBe("completed");
    expect(degraded.results[0].metrics).toEqual(first.results[0].metrics);
    expect(degraded.results[0].chartData).toMatchObject({
      status: "error", message: expect.stringContaining("前复权源暂时不可用"),
    });

    expect(first.experimentId).not.toBe(second.experimentId);
    expect(first.results[0].experimentId).toBe(first.experimentId);
    expect(first.request.caliberVersion).toBe(BACKTEST_CALIBER_VERSION);
    expect(first.results[0].chartData).toMatchObject({
      status: "ready",
      data: [
        {
          date: "2024-01-02",
          open: 4.9,
          high: 5.1,
          low: 4.8,
          close: 5,
          volume: 1000,
          adjustment: "qfq",
        },
        {
          date: "2024-02-01",
          open: 5,
          high: 5.3,
          low: 4.9,
          close: 5.2,
          volume: 1200,
          adjustment: "qfq",
        },
      ],
    });
    expect(first.results[0].provenance).toContainEqual(
      expect.objectContaining({
        source: "tencent",
        adjustment: "qfq",
      }),
    );
    expect(database.listBacktestExperiments()).toHaveLength(2);
  });

  it("在任何数据请求前拒绝重复标的", async () => {
    const { service } = await serviceWithDatabase();

    await expect(
      service.runBacktest({
        symbols: ["601398", "601398"],
        startDate: "2024-01-01",
        endDate: "2024-02-01",
        monthlyAmount: 3000,
        buyDay: 1,
      }),
    ).rejects.toThrow("回测标的不能重复");
    expect(fetchAStockUniverse).not.toHaveBeenCalled();
    expect(fetchUnadjustedPrices).not.toHaveBeenCalled();
  });

  it("ETF 标的使用 ETF 目录、双源行情与 ETF 分红完成回测", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "510300", name: "沪深300ETF", securityType: "etf" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(
      completeMarketResponse({
        rows: [
          { date: "2024-01-02", close: 3.5 },
          { date: "2024-01-15", close: 3.45 },
          { date: "2024-02-01", close: 3.6 },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-26T00:00:00Z",
          dataCutoff: "2024-02-01",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
    );
    vi.mocked(fetchAdjustedBars).mockResolvedValue(
      completeMarketResponse({
        rows: [
          {
            date: "2024-01-02",
            open: 3.5,
            high: 3.5,
            low: 3.5,
            close: 3.5,
            volume: 1_000,
            adjustment: "qfq",
          },
          {
            date: "2024-02-01",
            open: 3.6,
            high: 3.6,
            low: 3.6,
            close: 3.6,
            volume: 1_200,
            adjustment: "qfq",
          },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-26T00:00:00Z",
          dataCutoff: "2024-02-01",
          adjustment: "qfq",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
    );
    vi.mocked(fetchVerifiedCorporateActions).mockResolvedValue({
      rows: [
        {
          date: "2024-01-15",
          recordDate: "2024-01-12",
          paymentDate: "2024-01-18",
          perShare: 0.05,
          transferRatio: 0,
          bonusRatio: 0,
          status: "实施",
        },
      ],
      reportedActions: [],
      provenance: {
        source: "新浪 ETF 累计分红；东方财富基金 F10 独立校验通过",
        primarySource: "sina",
        fallbackUsed: false,
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-01-15",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    });

    const experiment = await service.runBacktest({
      symbols: ["510300"],
      startDate: "2024-01-01",
      endDate: "2024-02-01",
      monthlyAmount: 3000,
      buyDay: 1,
    });

    expect(experiment.results[0]).toMatchObject({
      symbol: "510300",
      name: "沪深300ETF",
      metrics: { totalDividend: 42.86 },
    });
    expect(fetchVerifiedCorporateActions).toHaveBeenCalledWith(
      "510300",
      "etf",
      "2024-01-01",
      "2024-02-01",
    );
    expect(fetchAStockUniverse).not.toHaveBeenCalled();
    expect(fetchDomesticEtfUniverse).not.toHaveBeenCalled();
  });

  const invalidRuntimeRequests: Array<
    [label: string, patch: Record<string, unknown>, expected: string]
  > = [
    [
      "非法日期",
      { startDate: "2024-02-30" },
      "回测日期必须是合法的 YYYY-MM-DD",
    ],
    [
      "无限金额",
      { monthlyAmount: Number.POSITIVE_INFINITY },
      "每月金额必须是大于 0 的有限数字",
    ],
    ["非法快捷区间", { rangeYears: 7 }, "快捷区间仅支持 3、5、10、15 年"],
    [
      "非法分红口径",
      { dividendTiming: "unknown" },
      "分红处理方式仅支持除权日或到账日",
    ],
  ];

  it.each(invalidRuntimeRequests)(
    "在任何数据请求前拒绝%s",
    async (_label, patch, expected) => {
      const { service } = await serviceWithDatabase();
      const invalidRequest = {
        symbols: ["601398"],
        startDate: "2024-01-01",
        endDate: "2024-02-01",
        monthlyAmount: 3000,
        buyDay: 1,
        ...patch,
      } as unknown as BacktestRequest;

      await expect(service.runBacktest(invalidRequest)).rejects.toThrow(
        expected,
      );
      expect(fetchAStockUniverse).not.toHaveBeenCalled();
      expect(fetchUnadjustedPrices).not.toHaveBeenCalled();
    },
  );

  it("展示各自实际区间，并报告配股和非严格同区间比较", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
        { symbol: "601916", name: "浙商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    vi.mocked(fetchUnadjustedPrices).mockImplementation(async (symbol) => completeMarketResponse({
      rows:
        symbol === "601398"
          ? [
              { date: "2024-01-02", close: 5 },
              { date: "2024-02-01", close: 5.2 },
            ]
          : [
              { date: "2024-01-15", close: 2.5 },
              { date: "2024-02-01", close: 2.6 },
            ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-02-01",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchAdjustedBars).mockImplementation(async (symbol) => {
      const close = symbol === "601398" ? 5 : 2.5;
      return completeMarketResponse({
        rows: [
          {
            date: symbol === "601398" ? "2024-01-02" : "2024-01-15",
            open: close,
            high: close,
            low: close,
            close,
            volume: 1000,
            adjustment: "qfq",
          },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-26T00:00:00Z",
          dataCutoff: "2024-02-01",
          adjustment: "qfq",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      });
    });
    vi.mocked(fetchVerifiedCorporateActions).mockImplementation(async (symbol) => ({
      rows: [],
      reportedActions:
        symbol === "601916"
          ? [
              {
                type: "rights_issue",
                sourceId: "42784",
                exDate: "2024-01-20",
                recordDate: "2024-01-19",
                paymentStartDate: "2024-01-21",
                paymentEndDate: "2024-01-25",
                listingDate: "2024-02-05",
                ratioPer10: 3,
                subscriptionPrice: 2.02,
              },
              {
                type: "rights_issue",
                sourceId: "after-cutoff",
                exDate: "2024-02-15",
                recordDate: "2024-02-14",
                paymentStartDate: "2024-02-16",
                paymentEndDate: "2024-02-20",
                listingDate: "2024-03-01",
                ratioPer10: 2,
                subscriptionPrice: 2.1,
              },
            ]
          : [],
      provenance: {
        source: "test-action",
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-02-01",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));

    const experiment = await service.runBacktest({
      symbols: ["601398", "601916"],
      startDate: "2024-01-01",
      endDate: "2024-02-01",
      monthlyAmount: 3000,
      buyDay: 1,
    });

    expect(experiment.results.map((result) => result.actualStartDate)).toEqual([
      "2024-01-02",
      "2024-01-15",
    ]);
    expect(experiment.results[0].warnings).toContainEqual(
      expect.stringContaining("非严格同区间比较"),
    );
    const rightsIssueWarnings = experiment.results[1].warnings.filter(
      (warning) => warning.startsWith("配股事件"),
    );
    expect(rightsIssueWarnings).toHaveLength(1);
    expect(rightsIssueWarnings[0]).toContain("登记日 2024-01-19");
    expect(service.getBacktestExperiment(experiment.experimentId).results[1].warnings)
      .toContain(rightsIssueWarnings[0]);
    expect(rightsIssueWarnings[0]).toContain("除权日 2024-01-20");
    expect(rightsIssueWarnings[0]).toContain("R1 假设不参与");
  });

  it("任一标的数据获取失败时不写入回测行情缓存", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
        { symbol: "601916", name: "浙商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    vi.mocked(fetchUnadjustedPrices)
      .mockResolvedValueOnce(completeMarketResponse({
        rows: [{ date: "2024-01-02", close: 5 }],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-26T00:00:00Z",
          dataCutoff: "2024-01-02",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }))
      .mockRejectedValueOnce(new Error("第二个标的响应结构损坏"));
    vi.mocked(fetchAdjustedBars).mockResolvedValue(completeMarketResponse({
      rows: [
        {
          date: "2024-01-02",
          open: 5,
          high: 5,
          low: 5,
          close: 5,
          volume: 1000,
          adjustment: "qfq",
        },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-01-02",
        adjustment: "qfq",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchVerifiedCorporateActions).mockResolvedValue({
      rows: [],
      reportedActions: [],
      provenance: {
        source: "test-action",
        fetchedAt: "2026-07-26T00:00:00Z",
        dataCutoff: "2024-01-02",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    });

    await expect(
      service.runBacktest({
        symbols: ["601398", "601916"],
        startDate: "2024-01-01",
        endDate: "2024-02-01",
        monthlyAmount: 3000,
        buyDay: 1,
      }),
    ).rejects.toThrow("第二个标的响应结构损坏");
    expect(database.listLiveMarketPrices()).toHaveLength(0);
    expect(database.listBacktestExperiments()).toEqual([]);
  });

  it("严格回测拒绝 incomplete 行情尾部且不保存 completed 实验", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      rows: [{ date: "2024-02-28", close: 5 }],
      requestedThrough: "2024-02-29",
      dataCutoff: "2024-02-28",
      tailStatus: "incomplete",
      issues: [
        { type: "gap", severity: "warning", message: "腾讯尾部不完整" },
        { type: "gap", severity: "warning", message: "新浪兜底失败" },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-30T00:00:00Z",
        dataCutoff: "2024-02-28",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
      officialCalendarYears: [],
      uncoveredCalendarYears: [],
    });
    vi.mocked(fetchAdjustedBars).mockResolvedValue(
      completeMarketResponse({
        rows: [
          {
            date: "2024-02-29",
            open: 5,
            high: 5,
            low: 5,
            close: 5,
            volume: 100,
            adjustment: "qfq",
          },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-30T00:00:00Z",
          dataCutoff: "2024-02-29",
          adjustment: "qfq",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
    );

    await expect(
      service.runBacktest({
        symbols: ["601398"],
        startDate: "2024-01-01",
        endDate: "2024-02-29",
        monthlyAmount: 3_000,
        buyDay: 1,
      }),
    ).rejects.toThrow(
      "601398 严格回测行情尾部不完整：腾讯尾部不完整；新浪兜底失败",
    );
    expect(fetchVerifiedCorporateActions).not.toHaveBeenCalled();
    expect(database.listBacktestExperiments()).toEqual([]);
    expect(database.listLiveMarketPrices()).toHaveLength(0);
  });

  /**
   * fetchMarketPrices 包装层曾遗漏 officialCalendarYears 与
   * uncoveredCalendarYears 字段转发，导致服务层永远读到空数组，最终错误
   * 标记为 strict。本测试验证全链路：mock 返回未覆盖年份 2016-2023 时，
   * 回测结果必须为 research（仅日历覆盖不完整，未触发真实行情异常）
   * 且 reasons 包含 calendar_coverage_partial。
   */
  it("未覆盖正式日历的年份触发 calendar_coverage_partial 并标记为 research", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    // 关键：mock 返回的对象必须包含 officialCalendarYears 与
    // uncoveredCalendarYears 字段（现在是必填）。
    // 2016-2023 没有正式日历，必须触发 calendar_coverage_partial 标记为 research。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      ...completeMarketResponse({
        rows: [
          { date: "2024-01-02", close: 5 },
          { date: "2026-07-31", close: 5.2 },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-31T00:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
      officialCalendarYears: [2024, 2025, 2026],
      uncoveredCalendarYears: [2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023],
    });
    vi.mocked(fetchAdjustedBars).mockResolvedValue(completeMarketResponse({
      rows: [
        {
          date: "2024-01-02",
          open: 4.9,
          high: 5.1,
          low: 4.8,
          close: 5,
          volume: 1000,
          adjustment: "qfq",
        },
        {
          date: "2026-07-31",
          open: 5,
          high: 5.3,
          low: 4.9,
          close: 5.2,
          volume: 1200,
          adjustment: "qfq",
        },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-31T00:00:00Z",
        dataCutoff: "2026-07-31",
        adjustment: "qfq",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchVerifiedCorporateActions).mockResolvedValue({
      rows: [],
      reportedActions: [],
      provenance: {
        source: "test-action",
        fetchedAt: "2026-07-31T00:00:00Z",
        dataCutoff: "2026-07-31",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    });

    const experiment = await service.runBacktest({
      symbols: ["601398"],
      startDate: "2016-08-02",
      endDate: "2026-07-31",
      monthlyAmount: 3000,
      buyDay: 1,
    });

    expect(experiment.dataQuality.level).toBe("research");
    // reasons 必须包含 calendar_coverage_partial
    expect(experiment.dataQuality.reasons).toContain("calendar_coverage_partial");
    // reasons 不应包含 cross_provider_common_gap（mock 数据没有共同缺口）
    expect(experiment.dataQuality.reasons).not.toContain("cross_provider_common_gap");
    // uncoveredCalendarYears 必须包含 2016-2023
    expect(experiment.dataQuality.uncoveredCalendarYears).toEqual([
      2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023,
    ]);
    expect(experiment.dataQuality.officialCalendarYears).toEqual([2024, 2025, 2026]);
    // 结果级别也应为 research
    expect(experiment.results[0].dataQuality.level).toBe("research");
    expect(experiment.results[0].dataQuality.reasons).toContain("calendar_coverage_partial");
    expect(experiment.results[0].dataQuality.reasons).not.toContain("cross_provider_common_gap");
    // 实验已持久化
    expect(database.listBacktestExperiments()).toHaveLength(1);
  });

  /**
   * 当请求区间只覆盖正式日历年份（2024-2026）且无任何 issues 时，
   * 回测结果必须为 strict，reasons 为空数组。
   */
  it("只覆盖正式日历年份且无 issues 时结果为 strict", async () => {
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    // 关键：officialCalendarYears 包含 2024-2026，uncoveredCalendarYears 为空。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      ...completeMarketResponse({
        rows: [
          { date: "2024-01-02", close: 5 },
          { date: "2026-07-31", close: 5.2 },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-31T00:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
      officialCalendarYears: [2024, 2025, 2026],
      uncoveredCalendarYears: [],
    });
    vi.mocked(fetchAdjustedBars).mockResolvedValue(completeMarketResponse({
      rows: [
        {
          date: "2024-01-02",
          open: 4.9,
          high: 5.1,
          low: 4.8,
          close: 5,
          volume: 1000,
          adjustment: "qfq",
        },
        {
          date: "2026-07-31",
          open: 5,
          high: 5.3,
          low: 4.9,
          close: 5.2,
          volume: 1200,
          adjustment: "qfq",
        },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-31T00:00:00Z",
        dataCutoff: "2026-07-31",
        adjustment: "qfq",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));
    vi.mocked(fetchVerifiedCorporateActions).mockResolvedValue({
      rows: [],
      reportedActions: [],
      provenance: {
        source: "test-action",
        fetchedAt: "2026-07-31T00:00:00Z",
        dataCutoff: "2026-07-31",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    });

    const experiment = await service.runBacktest({
      symbols: ["601398"],
      startDate: "2024-01-01",
      endDate: "2026-07-31",
      monthlyAmount: 3000,
      buyDay: 1,
    });

    expect(experiment.dataQuality.level).toBe("strict");
    // reasons 必须为空数组
    expect(experiment.dataQuality.reasons).toEqual([]);
    // uncoveredCalendarYears 必须为空
    expect(experiment.dataQuality.uncoveredCalendarYears).toEqual([]);
    expect(experiment.dataQuality.officialCalendarYears).toEqual([2024, 2025, 2026]);
    // 结果级别也应为 strict
    expect(experiment.results[0].dataQuality.level).toBe("strict");
    expect(experiment.results[0].dataQuality.reasons).toEqual([]);
    // 实验已持久化
    expect(database.listBacktestExperiments()).toHaveLength(1);
  });
});

describe("AppService 实盘流水", () => {
  it("追加修正原子保留原记录、冲正记录与修正后记录", async () => {
    const { service, database } = await serviceWithDatabase();
    const original = service.addLedger({
      type: "buy",
      businessDate: "2026-01-05",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 1_000,
      fee: 5,
    });

    const replacement = service.correctLedger(original.id, {
      type: "buy",
      businessDate: "2026-01-05",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 4,
      quantity: 100,
      fee: 1,
    });
    const rows = database.listLedger();

    expect(rows).toHaveLength(3);
    expect(rows.find((row) => row.id === original.id)).toBeDefined();
    expect(rows).toContainEqual(
      expect.objectContaining({
        type: "adjustment",
        reversesEntryId: original.id,
      }),
    );
    expect(replacement).toMatchObject({
      correctsEntryId: original.id,
      quantity: 100,
      price: 4,
    });
    expect(service.getPositionsOverview().positions[0]).toMatchObject({
      symbol: "601398",
      quantity: 100,
      cost: 401,
    });
  });

  it("已冲正流水不能重复冲正或修正", async () => {
    const { service } = await serviceWithDatabase();
    const original = service.addLedger({
      type: "buy",
      businessDate: "2026-01-05",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
    });
    service.reverseLedger(original.id, "测试冲正");

    expect(() => service.reverseLedger(original.id, "再次冲正")).toThrow(
      "已经被冲正或修正",
    );
    expect(() =>
      service.correctLedger(original.id, {
        type: "buy",
        businessDate: "2026-01-05",
        symbol: "601398",
        securityType: "stock",
        price: 4.9,
        quantity: 100,
      }),
    ).toThrow("已经被冲正或修正");
  });

  it("收益日历按历史持有区间补齐独立实盘行情缓存", async () => {
    const { service, database } = await serviceWithDatabase();
    for (const input of [
      {
        type: "buy" as const,
        businessDate: "2025-01-02",
        symbol: "601398",
        securityType: "stock" as const,
        price: 5,
        quantity: 37,
      },
      {
        type: "sell" as const,
        businessDate: "2025-02-05",
        symbol: "601398",
        securityType: "stock" as const,
        price: 5.2,
        quantity: 37,
      },
      {
        type: "buy" as const,
        businessDate: "2026-05-06",
        symbol: "601398",
        securityType: "stock" as const,
        price: 5.3,
        quantity: 37,
      },
      {
        type: "sell" as const,
        businessDate: "2026-06-08",
        symbol: "601398",
        securityType: "stock" as const,
        price: 5.4,
        quantity: 37,
      },
      {
        type: "buy" as const,
        businessDate: "2026-07-01",
        symbol: "601939",
        securityType: "stock" as const,
        price: 7,
        quantity: 101,
      },
    ]) {
      service.addLedger(input);
    }
    vi.mocked(fetchUnadjustedPrices).mockImplementation(
      async (symbol, startDate, endDate) => completeMarketResponse({
        rows: [
          { date: startDate, close: symbol === "601398" ? 5 : 7 },
          { date: endDate, close: symbol === "601398" ? 5.2 : 7.2 },
        ],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-28T01:00:00Z",
          dataCutoff: endDate,
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      }),
    );

    const expectedCurrentCutoff = "2026-07-31";
    const view = await service.getIncomeCalendar({
      month: "2026-07",
      scope: "all",
    });

    expect(fetchUnadjustedPrices).toHaveBeenCalledWith(
      "601398",
      "2025-01-02",
      "2025-02-05",
      undefined,
      [],
    );
    expect(fetchUnadjustedPrices).toHaveBeenCalledWith(
      "601939",
      "2026-07-01",
      expectedCurrentCutoff,
      undefined,
      [],
    );
    expect(fetchUnadjustedPrices).toHaveBeenCalledWith(
      "601398",
      "2026-05-06",
      "2026-06-08",
      undefined,
      [],
    );
    expect(fetchUnadjustedPrices).not.toHaveBeenCalledWith(
      "601398",
      "2025-02-03",
      "2026-05-06",
      undefined,
    );
    expect(database.listLiveMarketPrices()).toHaveLength(6);
    expect(view.quality.dataCutoff).toBe(expectedCurrentCutoff);

    vi.mocked(fetchUnadjustedPrices).mockClear();
    await service.getIncomeCalendar({
      month: "2026-07",
      scope: "all",
    });
    expect(fetchUnadjustedPrices).not.toHaveBeenCalled();
  });

  it.each([true, false])("月末缺价仅影响仍在持有的标的，持有=%s", async (held) => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-05T08:00:00Z"));
    const { service } = await serviceWithDatabase();
    const trade = { symbol: "601398", securityType: "stock" as const, quantity: 100 };
    service.addLedger({ ...trade, type: "buy", businessDate: "2026-07-29", price: 10 });
    if (!held) service.addLedger({ ...trade, type: "sell", businessDate: "2026-07-30", price: 11 });
    const response = completeMarketResponse({
      rows: [{ date: "2026-07-29", close: 10 }, { date: "2026-07-30", close: 11 }],
      provenance: { source: "tencent", primarySource: "tencent", fallbackUsed: false,
        adjustment: "none", fetchedAt: "2026-08-01T08:00:00Z", dataCutoff: "2026-07-30",
        caliberVersion: BACKTEST_CALIBER_VERSION },
    });
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      ...response, tailStatus: held ? "incomplete" : "complete",
    });
    const view = await service.getIncomeCalendar({ month: "2026-07", scope: "all" });
    expect(view.metrics.month.amount).toBe(held ? null : 100);
    if (held) {
      expect(view.metrics.month.rate).toBeNull();
      expect(view.quality.status).toBe("partial");
      expect(view.quality.missingDates).toContain("2026-07-31");
    }
  });

  it("历史月份以月内最后有效交易日作为实际数据截止", async () => {
    const { service } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-05-06",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
    });
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(completeMarketResponse({
      rows: [
        { date: "2026-05-06", close: 5 },
        { date: "2026-05-29", close: 5.2 },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-06-01T01:00:00Z",
        dataCutoff: "2026-05-29",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));

    const view = await service.getIncomeCalendar({
      month: "2026-05",
      scope: "all",
    });

    expect(fetchUnadjustedPrices).toHaveBeenCalledWith(
      "601398",
      "2026-05-06",
      "2026-05-31",
      undefined,
      [],
    );
    expect(view.quality.dataCutoff).toBe("2026-05-29");
    expect(view.quality.status).toBe("ready");

    vi.mocked(fetchUnadjustedPrices).mockClear();
    await service.getIncomeCalendar({ month: "2026-05", scope: "all" });
    expect(fetchUnadjustedPrices).not.toHaveBeenCalled();
  });

  it("非空覆盖只覆盖到实际数据截止日并继续补齐请求尾部", async () => {
    const { service, database } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-01",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
    });
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-06-01", close: 5 },
          { date: "2026-06-29", close: 5.1 },
        ],
        dividends: [],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-06-29T08:00:00Z",
          dataCutoff: "2026-06-29",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
        requestedFrom: "2026-06-01",
        requestedThrough: "2026-06-30",
      },
    ]);
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(completeMarketResponse({
      rows: [{ date: "2026-06-30", close: 5.2 }],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-06-30T08:00:00Z",
        dataCutoff: "2026-06-30",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
    }));

    const view = await service.getIncomeCalendar({
      month: "2026-06",
      scope: "all",
    });

    expect(fetchUnadjustedPrices).toHaveBeenCalledWith(
      "601398",
      "2026-06-30",
      "2026-06-30",
      undefined,
      [],
    );
    expect(view.quality.dataCutoff).toBe("2026-06-30");
    expect(view.quality.status).toBe("ready");
  });

  it("持仓刷新返回请求与实际截止日并将未确认尾部标记为 partial", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-29T08:00:00Z"));
    const { service, database } = await serviceWithDatabase();
    database.addLedger({
      id: "holding",
      type: "buy",
      businessDate: "2026-07-01",
      recordedAt: "2026-07-01T01:00:00Z",
      currency: "CNY",
      source: "user",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 100,
      fee: 0,
    });
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      rows: [{ date: "2026-07-28", close: 5.2 }],
      requestedThrough: "2026-07-29",
      dataCutoff: "2026-07-28",
      tailStatus: "incomplete",
      issues: [
        { type: "gap", severity: "warning", message: "腾讯行情尾部不完整" },
        { type: "gap", severity: "warning", message: "新浪兜底失败" },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-29T08:00:00Z",
        dataCutoff: "2026-07-28",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
      officialCalendarYears: [],
      uncoveredCalendarYears: [],
    });

    const result = await service.refreshPositionsMarket();

    expect(result).toMatchObject({
      requestedCutoff: "2026-07-29",
      actualCutoff: "2026-07-28",
      tailStatus: "incomplete",
      issues: expect.arrayContaining([
        "601398 行情尾部不完整：腾讯行情尾部不完整；新浪兜底失败",
        "行情仅更新至 2026-07-28，请求截止 2026-07-29 的尾部尚未确认完整",
      ]),
    });
    expect(result.overview.quality.status).toBe("partial");
    expect(result.overview.quality.issues).toContain(
      "行情仅更新至 2026-07-28，请求截止 2026-07-29 的尾部尚未确认完整",
    );
    expect(result.overview.positions[0].marketValue).toBeNull();
  });
});

describe("AppService 行情覆盖质量", () => {
  it("partial 覆盖使持仓读模型降级，数据库重开后仍为 partial", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-31T08:00:00Z"));
    const directory = mkdtempSync(join(tmpdir(), "stock-income-partial-"));
    temporaryDirectories.push(directory);
    const dbPath = join(directory, "app.sqlite");
    const database = await LocalDatabase.open(dbPath);
    openDatabases.push(database);
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    const service = new AppService(database);
    database.addLedger({
      id: "holding",
      type: "buy",
      businessDate: "2026-07-01",
      recordedAt: "2026-07-01T01:00:00Z",
      currency: "CNY",
      source: "user",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 100,
      fee: 0,
    });
    // 直接持久化一个 partial 覆盖：含 2026-07-15 内部错误，但 2026-07-31 有价格。
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-14", close: 5.1 },
          { date: "2026-07-16", close: 5.2 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-31T08:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          {
            date: "2026-07-15",
            type: "invalid_ohlcv",
            severity: "error",
            message: "OHLCV 校验失败：开盘价 0 非正数",
          },
        ],
      },
    ]);

    // 直接调用 getPositionsOverview，应感知 partial 状态。
    const overview1 = service.getPositionsOverview();
    expect(overview1.quality.status).toBe("partial");
    expect(
      overview1.quality.issues.some((issue) => issue.includes("2026-07-15")),
    ).toBe(true);

    // 覆盖记录已持久化 issues_json。
    const coverage = database.listLiveMarketCoverage(["601398"]);
    expect(coverage[0]?.resultStatus).toBe("partial");
    expect(coverage[0]?.issues?.length).toBe(1);
    expect(coverage[0]?.issues?.[0]?.date).toBe("2026-07-15");

    // 关闭数据库并重新打开，partial 状态应持久化。
    database.close();
    const reopened = await LocalDatabase.open(dbPath);
    openDatabases.push(reopened);
    const reopenedService = new AppService(reopened);
    const overview2 = reopenedService.getPositionsOverview();
    expect(overview2.quality.status).toBe("partial");
    expect(
      overview2.quality.issues.some((issue) => issue.includes("2026-07-15")),
    ).toBe(true);
  });

  it("完整覆盖替代 partial 后持仓质量恢复为 ready", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-31T08:00:00Z"));
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    database.addLedger({
      id: "holding",
      type: "buy",
      businessDate: "2026-07-01",
      recordedAt: "2026-07-01T01:00:00Z",
      currency: "CNY",
      source: "user",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 100,
      fee: 0,
    });
    // 先保存 partial 覆盖。
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-31T08:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          {
            date: "2026-07-15",
            type: "gap",
            severity: "error",
            message: "缺失 2026-07-15 行情",
          },
        ],
      },
    ]);
    expect(service.getPositionsOverview().quality.status).toBe("partial");

    // 用完整覆盖替代 partial（旧 partial 被删除）。
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-15", close: 5.2 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: {
          source: "tencent",
          primarySource: "tencent",
          fallbackUsed: false,
          fetchedAt: "2026-07-31T10:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
      },
    ]);
    expect(service.getPositionsOverview().quality.status).toBe("ready");
  });

  it("partial 但最新交易日存在时 tailStatus 为 complete", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-31T08:00:00Z"));
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    database.addLedger({
      id: "holding",
      type: "buy",
      businessDate: "2026-07-01",
      recordedAt: "2026-07-01T01:00:00Z",
      currency: "CNY",
      source: "user",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 100,
      fee: 0,
    });
    // 刷新返回 partial（内部 error）但 tailStatus = complete（最新日有价格）。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      rows: [
        { date: "2026-07-14", close: 5.1 },
        { date: "2026-07-16", close: 5.2 },
        { date: "2026-07-31", close: 5.3 },
      ],
      requestedThrough: "2026-07-31",
      dataCutoff: "2026-07-31",
      tailStatus: "complete",
      issues: [
        {
          date: "2026-07-15",
          type: "gap",
          severity: "error",
          message: "缺失 2026-07-15 行情",
        },
      ],
      provenance: {
        source: "tencent",
        primarySource: "tencent",
        fallbackUsed: false,
        fetchedAt: "2026-07-31T08:00:00Z",
        dataCutoff: "2026-07-31",
        adjustment: "none",
        caliberVersion: BACKTEST_CALIBER_VERSION,
      },
      officialCalendarYears: [],
      uncoveredCalendarYears: [],
    });

    const result = await service.refreshPositionsMarket();
    // tailStatus 只取决于最新交易日是否有价格，不因内部坏行降级。
    expect(result.tailStatus).toBe("complete");
    expect(result.actualCutoff).toBe("2026-07-31");
    // 但质量仍为 partial，因为存在 error 级别问题。
    expect(result.overview.quality.status).toBe("partial");
    expect(result.issues.some((issue) => issue.includes("2026-07-15"))).toBe(true);
  });

});

describe("AppService partial 覆盖完整区间替换", () => {
  const JULY_2026_WEEKDAYS = [
    "2026-07-01", "2026-07-02", "2026-07-03",
    "2026-07-06", "2026-07-07", "2026-07-08", "2026-07-09", "2026-07-10",
    "2026-07-13", "2026-07-14", "2026-07-15", "2026-07-16", "2026-07-17",
    "2026-07-20", "2026-07-21", "2026-07-22", "2026-07-23", "2026-07-24",
    "2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30", "2026-07-31",
  ];

  function julyWeekdayPrices(exclude?: string): { date: string; close: number }[] {
    return JULY_2026_WEEKDAYS
      .filter((d) => d !== exclude)
      .map((d) => ({ date: d, close: 5 + JULY_2026_WEEKDAYS.indexOf(d) * 0.01 }));
  }

  function tencentProvenance(
    dataCutoff: string,
    fetchedAt = "2026-07-31T08:00:00Z",
  ): MarketDataProvenance & { caliberVersion: string } {
    return {
      source: "tencent",
      primarySource: "tencent",
      fallbackUsed: false,
      fetchedAt,
      dataCutoff,
      adjustment: "none",
      caliberVersion: BACKTEST_CALIBER_VERSION,
    };
  }

  async function setupJulyHolding() {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-31T08:00:00Z"));
    const { service, database } = await serviceWithDatabase();
    seedStockUniverse(
      database,
      completeStockUniverse([
        { symbol: "601398", name: "工商银行", securityType: "stock" },
      ]),
      "cached",
      new Date().toISOString(),
    );
    database.addLedger({
      id: "holding",
      type: "buy",
      businessDate: "2026-07-01",
      recordedAt: "2026-07-01T01:00:00Z",
      currency: "CNY",
      source: "user",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      price: 5,
      quantity: 100,
      fee: 0,
    });
    return { service, database };
  }

  it("中间日期错误，修复后前缀价格不丢失", async () => {
    const { service, database } = await setupJulyHolding();
    // 持久化 partial 覆盖：07-15 存在错误，07-01/07-14/07-16/07-31 有价格。
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-14", close: 5.1 },
          { date: "2026-07-16", close: 5.2 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: tencentProvenance("2026-07-31"),
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          { date: "2026-07-15", type: "gap", severity: "error", message: "缺失 2026-07-15 行情" },
        ],
      },
    ]);
    // 模拟完整区间返回（包含 07-01 前缀）。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(
      completeMarketResponse({
        rows: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-14", close: 5.1 },
          { date: "2026-07-15", close: 5.15 },
          { date: "2026-07-16", close: 5.2 },
          { date: "2026-07-31", close: 5.3 },
        ],
        provenance: tencentProvenance("2026-07-31", "2026-07-31T10:00:00Z"),
      }),
    );

    await service.getIncomeCalendar({ month: "2026-07", scope: "all" });

    // 前缀价格 07-01、07-14 在替换后仍存在。
    const dates = database.listLiveMarketPrices(["601398"]).map((p) => p.date);
    expect(dates).toContain("2026-07-01");
    expect(dates).toContain("2026-07-14");
    // 覆盖已恢复为 data。
    const coverage = database.listLiveMarketCoverage(["601398"]);
    expect(coverage[0]?.resultStatus).toBe("data");
  });

  it("错误发生在 requestedFrom 当天时仍会重试", async () => {
    const { service, database } = await setupJulyHolding();
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-02", close: 5.01 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: tencentProvenance("2026-07-31"),
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          { date: "2026-07-01", type: "invalid_ohlcv", severity: "error", message: "07-01 OHLCV 非法" },
        ],
      },
    ]);
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(
      completeMarketResponse({
        rows: julyWeekdayPrices(),
        provenance: tencentProvenance("2026-07-31", "2026-07-31T10:00:00Z"),
      }),
    );

    await service.getIncomeCalendar({ month: "2026-07", scope: "all" });

    // 错误在 requestedFrom 当天也应重试完整区间。
    const calls = vi.mocked(fetchUnadjustedPrices).mock.calls.filter(
      (call) => call[0] === "601398",
    );
    expect(
      calls.some((call) => call[1] === "2026-07-01" && call[2] === "2026-07-31"),
    ).toBe(true);
  });

  it("无具体日期的 error 会重试整个区间", async () => {
    const { service, database } = await setupJulyHolding();
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: tencentProvenance("2026-07-31"),
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          { type: "invalid_ohlcv", severity: "error", message: "区间内存在非法 OHLCV" },
        ],
      },
    ]);
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(
      completeMarketResponse({
        rows: julyWeekdayPrices(),
        provenance: tencentProvenance("2026-07-31", "2026-07-31T10:00:00Z"),
      }),
    );

    await service.getIncomeCalendar({ month: "2026-07", scope: "all" });

    // 无日期 error 也应重试完整区间。
    const calls = vi.mocked(fetchUnadjustedPrices).mock.calls.filter(
      (call) => call[0] === "601398",
    );
    expect(
      calls.some((call) => call[1] === "2026-07-01" && call[2] === "2026-07-31"),
    ).toBe(true);
  });

  it("再次请求仍为 partial 时，价格范围不会逐步缩水", async () => {
    const { service, database } = await setupJulyHolding();
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: [
          { date: "2026-07-01", close: 5 },
          { date: "2026-07-14", close: 5.1 },
          { date: "2026-07-16", close: 5.2 },
          { date: "2026-07-31", close: 5.3 },
        ],
        dividends: [],
        provenance: tencentProvenance("2026-07-31"),
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          { date: "2026-07-15", type: "gap", severity: "error", message: "缺失 2026-07-15 行情" },
        ],
      },
    ]);
    // 模拟再次返回 partial（07-15 仍然错误）。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue({
      rows: [
        { date: "2026-07-01", close: 5 },
        { date: "2026-07-14", close: 5.1 },
        { date: "2026-07-16", close: 5.2 },
        { date: "2026-07-31", close: 5.3 },
      ],
      requestedThrough: "2026-07-31",
      dataCutoff: "2026-07-31",
      tailStatus: "complete",
      issues: [
        { date: "2026-07-15", type: "gap", severity: "error", message: "缺失 2026-07-15 行情" },
      ],
      provenance: tencentProvenance("2026-07-31", "2026-07-31T10:00:00Z"),
      officialCalendarYears: [],
      uncoveredCalendarYears: [],
    });

    // 第一次请求：partial → 重新请求完整区间 → 仍为 partial
    await service.getIncomeCalendar({ month: "2026-07", scope: "all" });
    // 第二次请求：仍为 partial → 应再次请求完整区间（不缩水）
    await service.getIncomeCalendar({ month: "2026-07", scope: "all" });

    const calls = vi.mocked(fetchUnadjustedPrices).mock.calls.filter(
      (call) => call[0] === "601398",
    );
    // 两次都应请求 07-01..07-31，不能缩水为 07-15..07-31 或 07-16..07-31。
    for (const call of calls) {
      expect(call[1]).toBe("2026-07-01");
      expect(call[2]).toBe("2026-07-31");
    }
    expect(calls.length).toBeGreaterThanOrEqual(2);
  });

  it("修复后收益日历全月收益与原始完整数据一致", async () => {
    const { service, database } = await setupJulyHolding();
    // 先保存 partial 覆盖（07-15 缺失）。
    database.saveLiveMarketPriceSnapshots([
      {
        symbol: "601398",
        prices: julyWeekdayPrices("2026-07-15"),
        dividends: [],
        provenance: tencentProvenance("2026-07-31"),
        requestedFrom: "2026-07-01",
        requestedThrough: "2026-07-31",
        resultStatus: "partial",
        issues: [
          { date: "2026-07-15", type: "gap", severity: "error", message: "缺失 2026-07-15 行情" },
        ],
      },
    ]);
    // 模拟完整区间返回。
    vi.mocked(fetchUnadjustedPrices).mockResolvedValue(
      completeMarketResponse({
        rows: julyWeekdayPrices(),
        provenance: tencentProvenance("2026-07-31", "2026-07-31T10:00:00Z"),
      }),
    );

    // 第一次：partial → 修复为完整 → 计算月度收益。
    const fixed = await service.getIncomeCalendar({ month: "2026-07", scope: "all" });
    expect(fixed.quality.status).toBe("ready");
    const fixedRate = fixed.metrics.month.rate;
    expect(fixedRate).not.toBeNull();

    // 第二次：完整覆盖 → 无需请求 → 计算月度收益。
    vi.mocked(fetchUnadjustedPrices).mockClear();
    const baseline = await service.getIncomeCalendar({ month: "2026-07", scope: "all" });
    expect(vi.mocked(fetchUnadjustedPrices)).not.toHaveBeenCalled();
    const baselineRate = baseline.metrics.month.rate;

    // 修复后全月收益与原始完整数据一致。
    expect(fixedRate).toBe(baselineRate);
  });
});

describe("AppService 分红候选确认与发现", () => {
  function makePendingDividend(overrides: Partial<PendingDividend> = {}): PendingDividend {
    return {
      id: "pending-1",
      symbol: "601398",
      instrumentName: "工商银行",
      securityType: "stock",
      exDate: "2026-07-15",
      recordDate: "2026-07-14",
      paymentDate: null,
      perShare: 0.2,
      holdingQuantity: 100,
      expectedAmount: 20,
      status: "pending",
      discoveredAt: "2026-07-15T00:00:00Z",
      source: "corporate_action",
      ...overrides,
    };
  }

  it("关联买入连续修正后可恢复，也可恢复旧版遗漏来源的修正链", async () => {
    const { service, database } = await serviceWithDatabase();
    const { database: target } = await serviceWithDatabase();
    const common = {
      symbol: "601398",
      securityType: "stock" as const,
      businessDate: "2026-07-15",
    };
    const dividend = service.addLedger({ ...common, type: "dividend", amount: 30 });
    const input = { ...common, type: "buy" as const, quantity: 3, price: 10 };
    const original = service.addLedger({ ...input, originDividendEntryId: dividend.id });
    const preview = service.previewLedger({ ...input, note: "第一次" }, original.id);
    expect(preview.normalizedInput.originDividendEntryId).toBe(dividend.id);
    const first = service.correctLedger(original.id, preview.normalizedInput);
    const last = service.correctLedger(first.id, { ...input, note: "第二次" });
    expect(last.originDividendEntryId).toBe(dividend.id);
    for (const legacy of [false, true]) {
      const payload = database.exportBackup();
      if (legacy) {
        for (const entry of payload.ledgerEntries.filter((row) => row.correctsEntryId)) {
          delete entry.originDividendEntryId;
        }
      }
      target.restoreBackup(
        validateBackup(payload, target.getSchemaVersion(), target.getSchemaFingerprint()),
      );
      const restored = target.listLedger();
      expect(restored).toHaveLength(6);
      expect(
        restored
          .filter((row) => row.type === "buy")
          .map((row) => row.originDividendEntryId),
      ).toEqual([dividend.id, dividend.id, dividend.id]);
      expect(restored.find((row) => row.id === last.id)?.correctsEntryId).toBe(first.id);
    }
  });

  it.each(["唯一匹配", "金额不符", "多笔匹配", "原流水已冲正"])(
    "确认候选时复核有效流水：%s",
    async (scenario) => {
      const { service, database } = await serviceWithDatabase();
      const candidate = makePendingDividend({
        paymentDate: "2026-07-15",
        perShare: 0.3,
        expectedAmount: 30,
      });
      service.addLedger({ type: "buy", symbol: candidate.symbol, securityType: "stock",
        businessDate: "2026-07-01", price: 5, quantity: candidate.holdingQuantity });
      database.insertPendingDividend(candidate);
      const input = {
        type: "dividend" as const,
        symbol: candidate.symbol,
        securityType: candidate.securityType,
        businessDate: "2026-07-15",
        recordDate: candidate.recordDate,
        amount: scenario === "金额不符" ? 29 : 30,
      };
      const recorded = service.addLedger(input);
      if (scenario === "多笔匹配") service.addLedger(input);
      if (scenario === "原流水已冲正") service.reverseLedger(recorded.id, "重新核对");
      const count = database.listLedger().length;
      if (scenario === "多笔匹配" || scenario === "金额不符") {
        expect(() => service.confirmPendingDividend(candidate.id, {})).toThrow("核对");
        expect(database.getPendingDividend(candidate.id)?.status).toBe("pending");
        expect(database.listLedger()).toHaveLength(count);
      } else {
        const confirmed = service.confirmPendingDividend(candidate.id, {});
        expect(database.getPendingDividend(candidate.id)?.linkedEntryId).toBe(
          confirmed.id,
        );
        expect(confirmed.amount).toBe(30);
        if (scenario === "唯一匹配") expect(confirmed.id).toBe(recorded.id);
        else expect(confirmed.id).not.toBe(recorded.id);
        expect(database.listLedger()).toHaveLength(
          count + Number(scenario === "原流水已冲正"),
        );
      }
    },
  );

  it("修正或冲正持仓后复核待确认候选，保留用户实际金额", async () => {
    const { service, database } = await serviceWithDatabase();
    const buy = { type: "buy" as const, symbol: "601398", securityType: "stock" as const,
      price: 10, quantity: 100, businessDate: "2026-07-01" };
    const original = service.addLedger(buy);
    const pending = makePendingDividend({ paymentDate: "2026-07-16" });
    database.insertPendingDividend(pending);
    const replacement = service.correctLedger(original.id, { ...buy, quantity: 200 });
    expect(service.listPendingDividends()[0]).toMatchObject({ holdingQuantity: 200, expectedAmount: 40 });
    expect(() => service.confirmPendingDividend(pending.id, {})).toThrow("登记日持股已变化");
    expect(() => service.confirmPendingDividend(pending.id, {
      expectedHoldingQuantity: 100, actualAmount: 20,
    })).toThrow("登记日持股已变化");
    const fact = service.confirmPendingDividend(pending.id, {
      expectedHoldingQuantity: 200, actualAmount: 38,
    });
    expect(fact.amount).toBe(38);
    database.insertPendingDividend({ ...pending, id: "other", recordDate: "2026-07-13" });
    service.reverseLedger(replacement.id, "冲正");
    expect(service.listPendingDividends()).toMatchObject([
      { status: "confirmed", confirmedAmount: 38, holdingQuantity: 200 },
    ]);
    expect(() => service.confirmPendingDividend("other", {})).toThrow("登记日持股");
    const backup = database.exportBackup();
    const check = () => validateBackup(backup, database.getSchemaVersion(), database.getSchemaFingerprint());
    expect(check).not.toThrow();
    backup.pendingDividends[0].linkedEntryId = "missing";
    expect(check).toThrow("原始到账流水");
  });

  it("确认分红时缺少到账日且未填写实际到账日则拒绝", async () => {
    const { service, database } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-01",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
      instrumentName: "工商银行",
    });
    database.insertPendingDividend(makePendingDividend({ paymentDate: null }));

    expect(() =>
      service.confirmPendingDividend("pending-1", { actualAmount: 20 }),
    ).toThrow("缺少分红到账日");
  });

  it("确认分红时填写实际到账日则成功写入且候选状态更新", async () => {
    const { service, database } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-01",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
      instrumentName: "工商银行",
    });
    database.insertPendingDividend(makePendingDividend({ paymentDate: null }));

    const result = service.confirmPendingDividend("pending-1", {
      actualAmount: 20,
      actualPaymentDate: "2026-07-20",
    });

    // 业务日期应为实际到账日，而非除权日
    expect(result.businessDate).toBe("2026-07-20");
    expect(result.type).toBe("dividend");
    // 候选状态在同一事务中更新为 confirmed
    const pending = database.getPendingDividend("pending-1");
    expect(pending?.status).toBe("confirmed");
    expect(pending?.linkedEntryId).toBe(result.id);
  });

  it("确认分红时候选已公告到账日则直接使用 paymentDate", async () => {
    const { service, database } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-01",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
      instrumentName: "工商银行",
    });
    database.insertPendingDividend(
      makePendingDividend({ paymentDate: "2026-07-18" }),
    );

    const result = service.confirmPendingDividend("pending-1", {
      actualAmount: 20,
    });

    expect(result.businessDate).toBe("2026-07-18");
  });

  it("发现分红时报告失败的标的并继续检查其他标的", async () => {
    const { service } = await serviceWithDatabase();
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-02",
      symbol: "601398",
      securityType: "stock",
      price: 5,
      quantity: 100,
      instrumentName: "工商银行",
    });
    service.addLedger({
      type: "buy",
      businessDate: "2026-06-02",
      symbol: "601939",
      securityType: "stock",
      price: 7,
      quantity: 100,
      instrumentName: "建设银行",
    });

    vi.mocked(fetchVerifiedCorporateActions).mockImplementation(async (symbol) => {
      if (symbol === "601939") throw new Error("数据源访问失败");
      return {
        rows: [],
        reportedActions: [],
        provenance: {
          source: "eastmoney",
          fetchedAt: "2026-07-31T00:00:00Z",
          dataCutoff: "2026-07-31",
          adjustment: "none",
          caliberVersion: BACKTEST_CALIBER_VERSION,
        },
      };
    });

    const result = await service.discoverPendingDividends();

    expect(result.checked).toBe(2);
    expect(result.failed).toBe(1);
    expect(result.discovered).toBe(0);
    expect(result.issues).toHaveLength(1);
    expect(result.issues[0]!.symbol).toBe("601939");
    expect(result.issues[0]!.message).toContain("数据源访问失败");
  });
});
