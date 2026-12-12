import { addDays, validDate } from "./dateUtils";
import {
  A_SHARE_MARKET_TIME_ZONE,
  currentMarketDate,
} from "../../shared/marketDate";
import type { MarketCalendarDiagnostic } from "../../shared/contracts";
import calendar2011 from "../data/market-calendar/2011.json";
import calendar2012 from "../data/market-calendar/2012.json";
import calendar2013 from "../data/market-calendar/2013.json";
import calendar2014 from "../data/market-calendar/2014.json";
import calendar2015 from "../data/market-calendar/2015.json";
import calendar2016 from "../data/market-calendar/2016.json";
import calendar2017 from "../data/market-calendar/2017.json";
import calendar2018 from "../data/market-calendar/2018.json";
import calendar2019 from "../data/market-calendar/2019.json";
import calendar2020 from "../data/market-calendar/2020.json";
import calendar2021 from "../data/market-calendar/2021.json";
import calendar2022 from "../data/market-calendar/2022.json";
import calendar2023 from "../data/market-calendar/2023.json";
import calendar2024 from "../data/market-calendar/2024.json";
import calendar2025 from "../data/market-calendar/2025.json";
import calendar2026 from "../data/market-calendar/2026.json";
import calendar2027 from "../data/market-calendar/2027.json";

export interface TradeDateContext {
  knownTradingDates: readonly string[];
}

interface AnnualMarketCalendar {
  year: number;
  status: "official" | "pending_official_schedule";
  source: string | null;
  sources?: string[];
  closures: Array<[string, string]>;
}

/**
 * 已发布年度安排使用上交所正式公告；尚未发布的年度只保留空文件和待更新
 * 状态，不猜测工作日休市。周末由独立规则处理。
 */
const ANNUAL_MARKET_CALENDARS = [
  calendar2011,
  calendar2012,
  calendar2013,
  calendar2014,
  calendar2015,
  calendar2016,
  calendar2017,
  calendar2018,
  calendar2019,
  calendar2020,
  calendar2021,
  calendar2022,
  calendar2023,
  calendar2024,
  calendar2025,
  calendar2026,
  calendar2027,
] as AnnualMarketCalendar[];
const CONFIRMED_MARKET_CLOSURES = ANNUAL_MARKET_CALENDARS
  .filter((calendar) => calendar.status === "official")
  .flatMap((calendar) => calendar.closures);

export function marketCalendarDiagnostics(
  now = new Date(),
): MarketCalendarDiagnostic[] {
  const diagnostics = ANNUAL_MARKET_CALENDARS.map(
    ({ year, status, source, sources }) => ({
      year,
      status,
      source: sources?.join(" | ") ?? source,
    }),
  );
  const currentYear = Number(currentMarketDate(now).slice(0, 4));
  if (!diagnostics.some((item) => item.year === currentYear)) {
    diagnostics.push({
      year: currentYear,
      status: "pending_official_schedule",
      source: null,
    });
  }
  return diagnostics.sort((left, right) => left.year - right.year);
}

/** 结束日必须可由独立日历验证，内部未覆盖年度由质量分级披露。 */
export function assertOfficialEndYear(endDate: string): void {
  if (!hasOfficialCalendar(Number(endDate.slice(0, 4)))) {
    throw new Error(`结束年度缺少官方日历：${endDate.slice(0, 4)}，请更新日历后重试`);
  }
}

export function assertValidMarketDateRange(
  startDate: string,
  endDate: string,
): void {
  if (!validDate(startDate) || !validDate(endDate) || startDate > endDate) {
    throw new Error("行情请求区间必须使用合法且有序的 YYYY-MM-DD");
  }
  assertOfficialEndYear(endDate);
}

function isWeekend(date: string): boolean {
  const weekday = new Date(`${date}T00:00:00Z`).getUTCDay();
  return weekday === 0 || weekday === 6;
}

export function isConfirmedMarketClosureDate(date: string): boolean {
  if (!validDate(date)) return false;
  return (
    isWeekend(date) ||
    CONFIRMED_MARKET_CLOSURES.some(
      ([start, end]) => start <= date && date <= end,
    )
  );
}

/**
 * 展开指定年度的法定休市日（不含周末）。
 *
 * 前端日期选择器需要与后端交易日规则一致，避免用户选中节假日后再被拒绝；
 * 只暴露已确认年度，`pending_official_schedule` 年度返回空数组。
 */
export function confirmedClosuresInYear(year: number): string[] {
  const calendar = ANNUAL_MARKET_CALENDARS.find(
    (item) => item.year === year && item.status === "official",
  );
  if (!calendar) return [];
  const dates: string[] = [];
  for (const [start, end] of calendar.closures) {
    for (let date = start; date <= end; date = addDays(date, 1)) {
      dates.push(date);
    }
  }
  return dates;
}

/**
 * 指定年度是否已有上交所正式公告日历。只有拥有正式日历的年度才能
 * 逐交易日核对行情完整性；其余年度只能确认周末。
 */
export function hasOfficialCalendar(year: number): boolean {
  return ANNUAL_MARKET_CALENDARS.some(
    (calendar) => calendar.year === year && calendar.status === "official",
  );
}

/**
 * 列出 `[startDate, endDate]` 内、拥有正式日历年度中应当有行情的交易日。
 * 不含正式日历的年度返回空数组，调用方不应据此判定完整性。
 */
export function expectedTradingDatesInRange(
  startDate: string,
  endDate: string,
): string[] {
  return expectedTradingDatesWithCoverage(startDate, endDate).expectedTradingDates;
}

/**
 * 交易日历覆盖信息。
 * - `expectedTradingDates`：只包含可由正式日历确认的预期交易日；
 * - `officialYears`：请求区间内拥有 official 年度日历的年份；
 * - `uncoveredYears`：请求区间内没有 official 日历的年份。
 *
 * 年份去重并升序排列。pending_official_schedule 不算 official。
 */
export interface MarketCalendarCoverage {
  expectedTradingDates: string[];
  officialYears: number[];
  uncoveredYears: number[];
}

/**
 * 列出 `[startDate, endDate]` 内的预期交易日，同时返回正式日历覆盖信息。
 *
 * 未覆盖正式日历的年份不生成预期交易日，但会在 uncoveredYears 中报告，
 * 供调用方将回测标记为 research（calendar_coverage_partial）。
 */
export function expectedTradingDatesWithCoverage(
  startDate: string,
  endDate: string,
): MarketCalendarCoverage {
  if (!validDate(startDate) || !validDate(endDate) || startDate > endDate) {
    return { expectedTradingDates: [], officialYears: [], uncoveredYears: [] };
  }
  const expectedTradingDates: string[] = [];
  const officialSet = new Set<number>();
  const uncoveredSet = new Set<number>();
  for (let date = startDate; date <= endDate; date = addDays(date, 1)) {
    const year = Number(date.slice(0, 4));
    if (hasOfficialCalendar(year)) {
      officialSet.add(year);
      if (!isConfirmedMarketClosureDate(date)) {
        expectedTradingDates.push(date);
      }
    } else {
      uncoveredSet.add(year);
    }
  }
  return {
    expectedTradingDates,
    officialYears: [...officialSet].sort((a, b) => a - b),
    uncoveredYears: [...uncoveredSet].sort((a, b) => a - b),
  };
}

export function isConfirmedMarketClosureRange(
  startDate: string,
  endDate: string,
): boolean {
  if (!validDate(startDate) || !validDate(endDate) || startDate > endDate) {
    return false;
  }
  for (
    let date = startDate;
    date <= endDate;
    date = addDays(date, 1)
  ) {
    if (!isConfirmedMarketClosureDate(date)) return false;
  }
  return true;
}

function marketClock(
  now: Date,
): { hour: number; minute: number } {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: A_SHARE_MARKET_TIME_ZONE,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const value = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(parts.find((part) => part.type === type)?.value ?? 0);
  return { hour: value("hour"), minute: value("minute") };
}

/**
 * 使用已知交易日历确定最近已完成交易日。
 *
 * 收盘后保留十分钟数据落盘缓冲，15:10 前不把当日视为正式收盘。
 */
export function latestCompletedTradingDate(
  now: Date,
  marketCalendar: readonly string[],
): string | null {
  const today = currentMarketDate(now);
  const { hour, minute } = marketClock(now);
  const afterClose = hour > 15 || (hour === 15 && minute >= 10);
  const upperBound = afterClose ? today : addDays(today, -1);
  return (
    [...new Set(marketCalendar)]
      .filter(validDate)
      .filter((date) => date <= upperBound)
      .sort()
      .at(-1) ?? null
  );
}

export function latestTradingDateInMonth(
  month: string,
  marketCalendar: readonly string[],
): string | null {
  if (!/^\d{4}-\d{2}$/.test(month)) {
    throw new Error("月份必须使用 YYYY-MM 格式");
  }
  return (
    [...new Set(marketCalendar)]
      .filter(validDate)
      .filter((date) => date.startsWith(month))
      .sort()
      .at(-1) ?? null
  );
}

/**
 * 首次联网且本地还没有交易日历时的保守请求上界。
 * 该函数只决定请求范围；最终数据截止日仍由返回的正式日线决定。
 */
export function latestWeekdayCandidate(now: Date = new Date()): string {
  const today = currentMarketDate(now);
  const { hour, minute } = marketClock(now);
  let candidate =
    hour > 15 || (hour === 15 && minute >= 10)
      ? today
      : addDays(today, -1);
  while (isConfirmedMarketClosureDate(candidate)) {
    candidate = addDays(candidate, -1);
  }
  return candidate;
}

export function tradeDateStatus(
  date: string,
  context?: TradeDateContext,
): "trading" | "closed" | "unknown" {
  if (!validDate(date)) return "closed";
  if (isConfirmedMarketClosureDate(date)) return "closed";
  if (!context) return "unknown";
  if (context.knownTradingDates.includes(date)) return "trading";
  return "unknown";
}
