import type { StockInfo } from "../../shared/contracts";
import {
  ETF_UNIVERSE_MIN_SIZE,
  STOCK_UNIVERSE_CACHE_MAX_AGE_MS,
  STOCK_UNIVERSE_MIN_SIZE,
} from "../../shared/constants";
import {
  fetchAStockUniverse,
  fetchDomesticEtfUniverse,
} from "../data/stockUniverse";
import type { LocalDatabase } from "../storage/database";

function isCompleteAStockUniverse(stocks: readonly StockInfo[]): boolean {
  return (
    stocks.length >= STOCK_UNIVERSE_MIN_SIZE &&
    stocks.every((item) => item.securityType !== "etf")
  );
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

/**
 * 证券目录用例：刷新、完整性门禁与本地快照回退。
 *
 * 目录是回测与实盘标的选择的唯一来源，因此"刷新失败只回退到上次完整快照"
 * 这一条规则只在本类里实现一次。
 */
export class CatalogService {
  constructor(private readonly database: LocalDatabase) {}

  /** 本地完整目录（股票 + ETF）；不做联网刷新。 */
  localStockUniverse(): StockInfo[] {
    return this.database.listStockUniverse();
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
}
