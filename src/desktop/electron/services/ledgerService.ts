import { randomUUID } from "node:crypto";
import { AppError } from "../../shared/apiError";
import type {
  LedgerEntry,
  LedgerEntryInput,
  LedgerImpactPreview,
  LedgerQuery,
  LedgerQueryResult,
  LedgerRecordView,
} from "../../shared/contracts";
import { currentMarketDate } from "../domain/dateUtils";
import {
  assertLedgerReversal,
  previewLedgerMutation,
} from "../domain/ledgerCommands";
import {
  exportLedgerRecords,
  getLedgerRecordById,
  queryLedgerRecords,
} from "../domain/ledgerQuery";
import { reduceLedger } from "../domain/ledgerReducer";
import type { LocalDatabase } from "../storage/database";
import type { CatalogService } from "./catalogService";
import { tradeDateContextFor } from "./tradeDateContext";

/**
 * 交易流水用例：查询、录入与追加式修正。
 *
 * 写入前统一用 `reduceLedger` 复验完整审计图，避免预览对象与实际持久化对象
 * 之间出现口径漂移。
 */
export class LedgerService {
  constructor(
    private readonly database: LocalDatabase,
    private readonly catalog: CatalogService,
  ) {}

  query(query: LedgerQuery): LedgerQueryResult {
    const entries = this.database.listLedger();
    const integrityError = this.integrityError(entries);
    return queryLedgerRecords(
      entries,
      this.catalog.localStockUniverse(),
      query,
      integrityError,
    );
  }

  /**
   * 导出场景一次性返回全量匹配流水，避免 `ledger:export` 在 IPC 层逐页调用
   * `query` 导致 `listLedger` 与完整性校验被重复执行。
   */
  export(query: LedgerQuery): LedgerQueryResult {
    const entries = this.database.listLedger();
    const integrityError = this.integrityError(entries);
    return exportLedgerRecords(
      entries,
      this.catalog.localStockUniverse(),
      query,
      integrityError,
    );
  }

  getRecord(entryId: string): LedgerRecordView {
    const row = getLedgerRecordById(
      this.database.listLedger(),
      this.catalog.localStockUniverse(),
      entryId,
    );
    if (!row) {
      throw new AppError("NOT_FOUND", "关联流水不存在或已无法读取");
    }
    return row;
  }

  add(input: LedgerEntryInput): LedgerEntry {
    const preview = this.preview(input);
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

  preview(input: LedgerEntryInput, replacingEntryId?: string): LedgerImpactPreview {
    return previewLedgerMutation(
      this.database.listLedger(),
      input,
      replacingEntryId,
      currentMarketDate(),
      tradeDateContextFor(this.database, input.symbol),
    );
  }

  correct(entryId: string, input: LedgerEntryInput): LedgerEntry {
    const entries = this.database.listLedger();
    const target = entries.find((entry) => entry.id === entryId);
    if (!target) {
      throw new AppError("NOT_FOUND", "找不到需要修正的原流水");
    }
    const preview = previewLedgerMutation(
      entries,
      input,
      entryId,
      currentMarketDate(),
      tradeDateContextFor(this.database, input.symbol),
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
      // 同一修正操作产生的两条记录共享 recordedAt；有效记录由
      // activeLedgerEntries 选出，排序不再依赖 +1ms 的时间戳技巧。
      recordedAt,
      correctedAt: recordedAt,
      currency: "CNY",
      source: "user",
      correctsEntryId: entryId,
    };
    // 最终随机 ID 与时间戳写入前再次验证完整审计图。
    reduceLedger([...entries, reversal, replacement], currentMarketDate());
    this.database.addLedgerEntries([reversal, replacement]);
    this.database.log(
      "info",
      `追加修正流水：${replacement.type} ${replacement.businessDate}`,
    );
    return replacement;
  }

  reverse(entryId: string, reason: string): LedgerEntry {
    const entries = this.database.listLedger();
    assertLedgerReversal(entries, entryId);
    const target = entries.find((item) => item.id === entryId);
    if (!target) {
      throw new AppError("NOT_FOUND", "找不到需要冲正的流水");
    }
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

  private integrityError(entries: readonly LedgerEntry[]): string | null {
    try {
      reduceLedger(entries, currentMarketDate());
      return null;
    } catch (error) {
      return error instanceof Error ? error.message : String(error);
    }
  }
}
