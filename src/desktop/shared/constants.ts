import productPolicy from "./product-policy.json";

export const BACKTEST_CALIBER_VERSION = "bank-dca-r1-node-v4";

export const BACKTEST_MAX_SYMBOLS = 10;
/** 最大回测年限只从 product-policy.json 读取，脚本与测试共用同一来源。 */
export const MAX_BACKTEST_YEARS = productPolicy.maxBacktestYears;
export const BACKTEST_RANGE_YEARS = [3, 5, 10, 15] as const;
if (Math.max(...BACKTEST_RANGE_YEARS) !== MAX_BACKTEST_YEARS) {
  throw new Error(
    `快捷回测年限与产品策略不一致：constants=${Math.max(...BACKTEST_RANGE_YEARS)}，policy=${MAX_BACKTEST_YEARS}`,
  );
}
export const BACKTEST_DIVIDEND_TIMINGS = [
  "ex_date",
  "payment_date",
] as const;
export const BACKTEST_DETAIL_PAGE_SIZE = 20;
/** 历史页只读取最近的实验摘要；数据库仍保留全部实验。 */
export const RECENT_BACKTEST_EXPERIMENT_LIMIT = 500;
export const STOCK_UNIVERSE_CACHE_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1_000;
/** 低于该数量的目录视为不完整，不能冒充全 A 股快照。 */
export const STOCK_UNIVERSE_MIN_SIZE = 1_000;
/** 境内交易所 ETF 目录过小时视为接口降级或字段变化。 */
// 东财境内交易所 ETF 目录在 2026-07 实际约 1,500 只；低于 1,000
// 通常意味着只取得了接口单页（默认最多 100 条），不能覆盖完整快照。
export const ETF_UNIVERSE_MIN_SIZE = 1_000;
export const DATA_SOURCE_THROTTLE_MS = 1_200;
export const LIVE_PRICE_STALE_AFTER_DAYS = 5;
export const LIVE_PRICE_REFRESH_LOOKBACK_MONTHS = 13;
export const LIVE_RECENT_LEDGER_LIMIT = 8;
export const LIVE_LEDGER_PAGE_SIZES = [20, 50, 100] as const;
export const LIVE_PERFORMANCE_PERIOD_DAYS = {
  day: 1,
  week: 7,
  month: 31,
  threeMonths: 92,
  sixMonths: 183,
  year: 366,
} as const;

export const DEFAULT_BACKTEST_SYMBOLS = ["601398", "601288", "601166"] as const;

export const BACKTEST_RANGE_LABELS: Readonly<Record<number, string>> = {
  3: "三年",
  5: "五年",
  10: "十年",
  15: "十五年",
};
