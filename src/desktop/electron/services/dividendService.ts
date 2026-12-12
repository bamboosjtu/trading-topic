import { randomUUID } from "node:crypto";
import { AppError } from "../../shared/apiError";
import type {
  ConfirmPendingDividendInput,
  LedgerEntry,
  PendingDividend,
  PendingDividendDiscoveryIssue,
  PendingDividendDiscoveryResult,
} from "../../shared/contracts";
import { fetchVerifiedCorporateActions } from "../data/corporateActions";
import { currentMarketDate } from "../domain/dateUtils";
import { activeLedgerEntries } from "../domain/ledgerReducer";
import { currentDividendEstimate, discoverPendingDividends } from "../domain/dividendDiscovery";
import type { LocalDatabase } from "../storage/database";
import type { LedgerService } from "./ledgerService";

/**
 * 待确认分红用例：从公司行动推算候选，再由用户确认成正式分红事实。
 *
 * 确认必须落到"实际到账日"，没有到账日证据时拒绝，而不是默认用除权日。
 */
export class DividendService {
  constructor(
    private readonly database: LocalDatabase,
    private readonly ledger: LedgerService,
  ) {}

  async discoverPendingDividends(): Promise<PendingDividendDiscoveryResult> {
    const entries = this.database.listLedger();
    const stocks = this.database.listStockUniverse();
    const stockLookup = new Map(stocks.map((stock) => [stock.symbol, stock]));

    const symbols = new Set(
      entries.filter((entry) => entry.symbol).map((entry) => entry.symbol!),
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

    // 按标的分别计算最早持仓日，避免为 2026 年才建仓的标的拉取 2020 年起的公司行动。
    const earliestHoldingDateBySymbol = new Map<string, string>();
    for (const entry of entries) {
      if (!entry.symbol) continue;
      const prev = earliestHoldingDateBySymbol.get(entry.symbol);
      if (!prev || entry.businessDate < prev) {
        earliestHoldingDateBySymbol.set(entry.symbol, entry.businessDate);
      }
    }

    const corporateActions = new Map<
      string,
      {
        dividends: Awaited<ReturnType<typeof fetchVerifiedCorporateActions>>["rows"];
        fetchedAt: string;
      }
    >();
    const endDate = currentMarketDate();
    const issues: PendingDividendDiscoveryIssue[] = [];
    let failed = 0;
    let checked = 0;

    for (const symbol of symbols) {
      const earliest = earliestHoldingDateBySymbol.get(symbol);
      if (!earliest) continue;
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
        // 单个标的失败不阻断其余标的，但必须把原因返回给界面。
        failed += 1;
        issues.push({
          symbol,
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }

    // 联网期间可能已修正流水，发现时重新读取登记日事实。
    const latestEntries = this.database.listLedger();
    const existingPending = this.database.listPendingDividends();
    const existingPendingKeys = new Set(
      existingPending.map((pending) => `${pending.symbol}:${pending.recordDate}`),
    );
    const existingDividendKeys = new Set(
      activeLedgerEntries(latestEntries, endDate)
        .effective.filter(
          (entry) => entry.type === "dividend" && entry.symbol && entry.recordDate,
        )
        .map((entry) => `${entry.symbol}:${entry.recordDate}`),
    );

    const candidates = discoverPendingDividends({
      entries: latestEntries,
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

  listPendingDividends(): PendingDividend[] {
    const entries = this.database.listLedger();
    return this.database.listPendingDividends()
      .map((item) => currentDividendEstimate(item, entries))
      .filter((item) => item.status !== "pending" || item.holdingQuantity > 0);
  }

  confirmPendingDividend(
    id: string,
    input: ConfirmPendingDividendInput,
  ): LedgerEntry {
    const pending = this.database.getPendingDividend(id);
    if (!pending) {
      throw new AppError("NOT_FOUND", "待确认分红不存在");
    }
    if (pending.status !== "pending") {
      throw new AppError(
        "CONFLICT",
        `待确认分红状态为 ${pending.status}，无法确认`,
      );
    }

    // 业务日期必须是实际到账日。用户填写的实际到账日优先于公告到账日。
    const dividendDate = input.actualPaymentDate ?? pending.paymentDate;
    if (!dividendDate) {
      throw new AppError(
        "VALIDATION",
        "缺少分红到账日：候选未公告到账日且用户未填写实际到账日，不能默认用除权日代替",
      );
    }
    if (pending.exDate && dividendDate < pending.exDate) {
      throw new AppError(
        "VALIDATION",
        `分红到账日 ${dividendDate} 不能早于除权日 ${pending.exDate}`,
      );
    }
    const today = currentMarketDate();
    if (dividendDate > today) {
      throw new AppError(
        "VALIDATION",
        `分红到账日 ${dividendDate} 不能晚于当前交易日 ${today}`,
      );
    }

    const estimate = currentDividendEstimate(pending, this.database.listLedger());
    const expected = input.expectedHoldingQuantity ?? pending.holdingQuantity;
    if (!estimate.holdingQuantity || estimate.holdingQuantity !== expected) {
      throw new AppError("CONFLICT", "登记日持股已变化，请刷新并重新核对分红金额");
    }
    const amount = input.actualAmount ?? estimate.expectedAmount;

    const preview = this.ledger.preview({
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
    const confirmed = this.database.confirmPendingDividendAtomically({
      pendingId: id,
      expectedHoldingQuantity: expected,
      dividendEntry,
      actualAmount: amount,
    });
    this.database.log(
      "info",
      `确认分红到账：${pending.symbol} ${dividendDate}`,
    );
    return confirmed;
  }

  ignorePendingDividend(id: string): void {
    const pending = this.database.getPendingDividend(id);
    if (!pending) {
      throw new AppError("NOT_FOUND", "待确认分红不存在");
    }
    if (pending.status !== "pending") {
      throw new AppError(
        "CONFLICT",
        `待确认分红状态为 ${pending.status}，无法忽略`,
      );
    }
    this.database.updatePendingDividendStatus(id, "ignored");
  }
}
