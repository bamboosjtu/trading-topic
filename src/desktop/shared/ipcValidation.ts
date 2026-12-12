/**
 * IPC 入口的最小运行时校验。
 *
 * 渲染进程是可信的，但 IPC 参数仍然是跨进程输入：类型只在编译期成立，
 * 运行时可能来自任意对象。这里不做完整领域校验（领域层仍负责业务规则），
 * 只保证结构、枚举与日期格式不把非法值送进 SQLite。
 */
import { AppError } from "./apiError";
import type {
  BacktestRequest,
  BacktestWorkspaceState,
  ConfirmPendingDividendInput,
  IncomeCalendarQuery,
  LedgerEntryInput,
  LedgerQuery,
  SecurityTradingInterruption,
} from "./contracts";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const SYMBOL = /^\d{6}$/;

function fail(message: string): never {
  throw new AppError("VALIDATION", message);
}

export function assertNonEmptyString(value: unknown, label: string): string {
  if (typeof value !== "string" || !value.trim()) {
    fail(`${label}必须是非空字符串`);
  }
  return value;
}

export function assertIdentifier(value: unknown, label: string): string {
  if (typeof value !== "string" || !value.trim() || value.length > 200) {
    fail(`${label}必须是合法的标识`);
  }
  return value;
}

export function assertIsoDate(value: unknown, label: string): string {
  if (typeof value !== "string" || !ISO_DATE.test(value)) {
    fail(`${label}必须是 YYYY-MM-DD`);
  }
  const [year, month, day] = value.split("-").map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    fail(`${label}不是合法日期`);
  }
  return value;
}

export function assertSymbol(value: unknown, label = "证券代码"): string {
  if (typeof value !== "string" || !SYMBOL.test(value)) {
    fail(`${label}必须是 6 位数字`);
  }
  return value;
}

export function assertOptionalSymbol(value: unknown, label = "证券代码"): string | undefined {
  if (value === undefined) return undefined;
  return assertSymbol(value, label);
}

export function assertOneOf<T extends string>(
  value: unknown,
  allowed: readonly T[],
  label: string,
): T {
  if (typeof value !== "string" || !allowed.includes(value as T)) {
    fail(`${label}必须是 ${allowed.join(" / ")} 之一`);
  }
  return value as T;
}

export function assertTimestamp(value: unknown, label: string): string {
  if (typeof value !== "string" || Number.isNaN(Date.parse(value))) {
    fail(`${label}必须是合法的时间戳`);
  }
  return value;
}

/** 停复牌证据的手工录入输入。 */
export function assertTradingInterruptionInput(input: unknown): {
  symbol: string;
  startDate: string;
  endDate: string;
  reason: SecurityTradingInterruption["reason"];
  source: string;
  sourceId?: string;
  fetchedAt?: string;
} {
  if (!input || typeof input !== "object") {
    fail("停复牌证据必须是对象");
  }
  const record = input as Record<string, unknown>;
  const symbol = assertSymbol(record.symbol);
  const startDate = assertIsoDate(record.startDate, "停牌开始日");
  const endDate = assertIsoDate(record.endDate, "停牌结束日");
  if (startDate > endDate) {
    fail("停牌开始日不能晚于结束日");
  }
  const reason = assertOneOf(
    record.reason,
    ["suspension", "delisted", "not_yet_listed"] as const,
    "停复牌原因",
  );
  const source = assertNonEmptyString(record.source, "证据来源");
  const sourceId =
    record.sourceId === undefined
      ? undefined
      : assertNonEmptyString(record.sourceId, "证据来源编号");
  const fetchedAt =
    record.fetchedAt === undefined
      ? undefined
      : assertTimestamp(record.fetchedAt, "证据获取时间");
  return { symbol, startDate, endDate, reason, source, sourceId, fetchedAt };
}

export function assertDeleteInterruptionInput(input: unknown): {
  symbol: string;
  startDate: string;
  endDate: string;
  reason: SecurityTradingInterruption["reason"];
} {
  if (!input || typeof input !== "object") {
    fail("停复牌证据必须是对象");
  }
  const record = input as Record<string, unknown>;
  return {
    symbol: assertSymbol(record.symbol),
    startDate: assertIsoDate(record.startDate, "停牌开始日"),
    endDate: assertIsoDate(record.endDate, "停牌结束日"),
    reason: assertOneOf(
      record.reason,
      ["suspension", "delisted", "not_yet_listed"] as const,
      "停复牌原因",
    ),
  };
}

const ENTRY_TYPES = ["buy", "sell", "dividend", "adjustment"] as const;
const PAGE_SIZES = [20, 50, 100] as const;

/** 交易流水查询。 */
export function assertLedgerQuery(input: unknown): LedgerQuery {
  if (!input || typeof input !== "object") fail("流水查询必须是对象");
  const record = input as Record<string, unknown>;
  const query: LedgerQuery = {
    page: Number(record.page ?? 1),
    pageSize: Number(record.pageSize ?? 20) as LedgerQuery["pageSize"],
  };
  if (!Number.isInteger(query.page) || query.page < 1 || query.page > 10_000) {
    fail("页码必须是 1 到 10000 的整数");
  }
  if (!(PAGE_SIZES as readonly number[]).includes(query.pageSize as number)) {
    fail(`分页大小必须是 ${PAGE_SIZES.join(" / ")} 之一`);
  }
  if (record.startDate !== undefined) {
    query.startDate = assertIsoDate(record.startDate, "开始日期");
  }
  if (record.endDate !== undefined) {
    query.endDate = assertIsoDate(record.endDate, "结束日期");
  }
  if (
    query.startDate &&
    query.endDate &&
    query.startDate > query.endDate
  ) {
    fail("开始日期不能晚于结束日期");
  }
  if (record.entryTypes !== undefined) {
    if (!Array.isArray(record.entryTypes)) fail("流水类型必须是数组");
    query.entryTypes = record.entryTypes.map((type) =>
      assertOneOf(type, ENTRY_TYPES, "流水类型"),
    );
  }
  if (record.securityType !== undefined) {
    query.securityType = assertOneOf(
      record.securityType,
      ["stock", "etf"] as const,
      "资产类型",
    );
  }
  if (record.symbol !== undefined) {
    query.symbol = assertSymbol(record.symbol);
  }
  if (record.keyword !== undefined) {
    const keyword = assertNonEmptyString(record.keyword, "关键字");
    if (keyword.length > 50) fail("关键字过长");
    query.keyword = keyword;
  }
  return query;
}

/** 收益日历查询。 */
export function assertIncomeCalendarQuery(input: unknown): IncomeCalendarQuery {
  if (!input || typeof input !== "object") fail("收益日历查询必须是对象");
  const record = input as Record<string, unknown>;
  const month = assertNonEmptyString(record.month, "月份");
  if (!/^\d{4}-\d{2}$/.test(month)) fail("月份必须是 YYYY-MM");
  const monthNumber = Number(month.slice(5, 7));
  if (monthNumber < 1 || monthNumber > 12) fail("月份不合法");
  const query: IncomeCalendarQuery = {
    month,
    scope: assertOneOf(record.scope, ["all", "current"] as const, "统计范围"),
  };
  if (record.symbol !== undefined) {
    query.symbol = assertSymbol(record.symbol);
  }
  return query;
}

/** 冲正原因：允许为空（领域层会补默认值），但必须有长度上限。 */
export function assertReversalReason(value: unknown): string {
  if (typeof value !== "string") fail("冲正原因必须是字符串");
  if (value.length > 500) fail("冲正原因过长");
  return value;
}

function assertFiniteNumber(value: unknown, label: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    fail(`${label}必须是有限数字`);
  }
  return value;
}

function assertOptionalFiniteNumber(value: unknown, label: string): number | undefined {
  if (value === undefined) return undefined;
  return assertFiniteNumber(value, label);
}

function assertOptionalText(value: unknown, label: string, maxLength: number): string | undefined {
  if (value === undefined) return undefined;
  if (typeof value !== "string") fail(`${label}必须是字符串`);
  if (value.length > maxLength) fail(`${label}过长`);
  return value;
}

/** 买卖/分红/修正录入的最小结构校验；业务规则仍由领域层负责。 */
export function assertLedgerEntryInput(input: unknown): LedgerEntryInput {
  if (!input || typeof input !== "object") fail("流水输入必须是对象");
  const record = input as Record<string, unknown>;
  const result: LedgerEntryInput = {
    type: assertOneOf(record.type, ENTRY_TYPES, "流水类型"),
    businessDate: assertIsoDate(record.businessDate, "业务日期"),
  };
  if (record.securityType !== undefined) {
    result.securityType = assertOneOf(
      record.securityType,
      ["stock", "etf"] as const,
      "资产类型",
    );
  }
  if (record.symbol !== undefined) result.symbol = assertSymbol(record.symbol);
  const instrumentName = assertOptionalText(record.instrumentName, "标的名称", 100);
  if (instrumentName !== undefined) result.instrumentName = instrumentName;
  const note = assertOptionalText(record.note, "备注", 1_000);
  if (note !== undefined) result.note = note;
  const amount = assertOptionalFiniteNumber(record.amount, "金额");
  if (amount !== undefined) result.amount = amount;
  const price = assertOptionalFiniteNumber(record.price, "价格");
  if (price !== undefined) result.price = price;
  const quantity = assertOptionalFiniteNumber(record.quantity, "数量");
  if (quantity !== undefined) result.quantity = quantity;
  const fee = assertOptionalFiniteNumber(record.fee, "费用");
  if (fee !== undefined) result.fee = fee;
  const perShare = assertOptionalFiniteNumber(record.perShare, "每股分红");
  if (perShare !== undefined) result.perShare = perShare;
  if (record.recordDate !== undefined) {
    result.recordDate = assertIsoDate(record.recordDate, "登记日");
  }
  if (record.reversesEntryId !== undefined) {
    result.reversesEntryId = assertIdentifier(record.reversesEntryId, "被冲正流水");
  }
  if (record.correctsEntryId !== undefined) {
    result.correctsEntryId = assertIdentifier(record.correctsEntryId, "被修正流水");
  }
  if (record.originDividendEntryId !== undefined) {
    result.originDividendEntryId = assertIdentifier(
      record.originDividendEntryId,
      "关联分红流水",
    );
  }
  return result;
}

export function assertConfirmPendingDividendInput(
  input: unknown,
): ConfirmPendingDividendInput {
  if (input === undefined) return {};
  if (!input || typeof input !== "object") fail("确认输入必须是对象");
  const record = input as Record<string, unknown>;
  const result: ConfirmPendingDividendInput = {};
  if (record.expectedHoldingQuantity !== undefined) {
    const quantity = assertFiniteNumber(record.expectedHoldingQuantity, "登记日持股");
    if (!Number.isSafeInteger(quantity) || quantity <= 0) fail("登记日持股必须为正整数");
    result.expectedHoldingQuantity = quantity;
  }
  const actualAmount = assertOptionalFiniteNumber(record.actualAmount, "实际到账金额");
  if (actualAmount !== undefined) {
    if (actualAmount <= 0) fail("实际到账金额必须大于 0");
    result.actualAmount = actualAmount;
  }
  if (record.actualPaymentDate !== undefined) {
    result.actualPaymentDate = assertIsoDate(record.actualPaymentDate, "实际到账日");
  }
  return result;
}

/** 回测请求的 IPC 形状校验；业务规则仍由领域层 assertBacktestRequest 负责。 */
export function assertBacktestRequestInput(input: unknown): BacktestRequest {
  if (!input || typeof input !== "object") fail("回测请求必须是对象");
  const record = input as Record<string, unknown>;
  if (!Array.isArray(record.symbols) || record.symbols.length === 0) {
    fail("回测标的必须是非空数组");
  }
  const symbols = record.symbols.map((symbol) => assertSymbol(symbol));
  const request: BacktestRequest = {
    symbols,
    startDate: assertIsoDate(record.startDate, "回测开始日"),
    endDate: assertIsoDate(record.endDate, "回测结束日"),
    monthlyAmount: assertFiniteNumber(record.monthlyAmount, "每月金额"),
    buyDay: assertFiniteNumber(record.buyDay, "买入日"),
  };
  if (!Number.isInteger(request.buyDay)) fail("买入日必须是整数");
  if (record.rangeYears !== undefined) {
    if (typeof record.rangeYears !== "number" || !Number.isInteger(record.rangeYears)) {
      fail("快捷区间必须是整数年限");
    }
    if (![3, 5, 10, 15].includes(record.rangeYears)) {
      fail("快捷区间仅支持 3 / 5 / 10 / 15 年");
    }
    request.rangeYears = record.rangeYears as BacktestRequest["rangeYears"];
  }
  if (record.dividendTiming !== undefined) {
    request.dividendTiming = assertOneOf(
      record.dividendTiming,
      ["ex_date", "payment_date"] as const,
      "分红处理方式",
    );
  }
  if (record.caliberVersion !== undefined) {
    request.caliberVersion = assertNonEmptyString(record.caliberVersion, "计算口径版本");
  }
  return request;
}

/** 工作区自动保存的载荷：只校验结构，避免非法形状写进 SQLite。 */
export function assertBacktestWorkspaceState(input: unknown): BacktestWorkspaceState {
  if (!input || typeof input !== "object") fail("工作区状态必须是对象");
  const record = input as Record<string, unknown>;
  const chartMetric = assertOneOf(
    record.chartMetric,
    ["kline", "return", "drawdown"] as const,
    "图表指标",
  );
  const candlePeriod = assertOneOf(
    record.candlePeriod,
    ["day", "week", "month"] as const,
    "K 线周期",
  );
  const chartSymbol = assertNonEmptyString(record.chartSymbol, "K 线标的");
  const activeExperimentId =
    record.activeExperimentId === undefined
      ? undefined
      : assertIdentifier(record.activeExperimentId, "当前实验");
  return {
    request: assertBacktestRequestInput(record.request),
    chartMetric,
    candlePeriod,
    chartSymbol,
    ...(activeExperimentId ? { activeExperimentId } : {}),
    updatedAt: assertTimestamp(record.updatedAt, "工作区更新时间"),
  };
}
