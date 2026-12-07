import { describe, expect, it } from "vitest";
import { BACKTEST_RANGE_YEARS, MAX_BACKTEST_YEARS } from "../../shared/constants";
import {
  confirmedClosuresInYear,
  expectedTradingDatesWithCoverage,
  isConfirmedMarketClosureDate,
  isConfirmedMarketClosureRange,
  latestCompletedTradingDate,
  latestTradingDateInMonth,
  latestWeekdayCandidate,
  marketCalendarDiagnostics,
  tradeDateStatus,
} from "./marketCalendar";
import { currentMarketDate } from "./dateUtils";

describe("正式收盘日边界", () => {
  const calendar = [
    "2026-07-24",
    "2026-07-27",
    "2026-07-28",
    "2026-07-31",
  ];

  it("交易日收盘前使用上一交易日，收盘缓冲后使用当日", () => {
    expect(
      latestCompletedTradingDate(
        new Date("2026-07-28T06:30:00Z"),
        calendar,
      ),
    ).toBe("2026-07-27");
    expect(
      latestCompletedTradingDate(
        new Date("2026-07-28T07:11:00Z"),
        calendar,
      ),
    ).toBe("2026-07-28");
  });

  it("周末和历史月份使用最近有效交易日", () => {
    expect(
      latestCompletedTradingDate(
        new Date("2026-08-01T08:00:00Z"),
        calendar,
      ),
    ).toBe("2026-07-31");
    expect(latestTradingDateInMonth("2026-07", calendar)).toBe("2026-07-31");
  });

  it("独立交易日历确认春节、国庆和调休周末均为休市日", () => {
    const context = {
      knownTradingDates: ["2026-02-24", "2026-10-08"],
    };
    expect(tradeDateStatus("2026-02-23", context)).toBe("closed");
    expect(tradeDateStatus("2026-02-24", context)).toBe("trading");
    expect(tradeDateStatus("2026-10-07", context)).toBe("closed");
    expect(tradeDateStatus("2026-10-08", context)).toBe("trading");
    expect(tradeDateStatus("2026-02-28", context)).toBe("closed");
  });

  it("证券自身覆盖区间没有价格行时不冒充市场休市", () => {
    const context = {
      knownTradingDates: [],
    };
    expect(tradeDateStatus("2026-07-27", context)).toBe("unknown");
    expect(isConfirmedMarketClosureRange("2026-02-15", "2026-02-23")).toBe(
      true,
    );
    expect(isConfirmedMarketClosureRange("2026-07-27", "2026-07-28")).toBe(
      false,
    );
  });

  it("识别 2011 至 2026 年官方法定休市日及后续调整", () => {
    expect(isConfirmedMarketClosureDate("2011-02-02")).toBe(true);
    expect(isConfirmedMarketClosureDate("2015-09-03")).toBe(true);
    expect(isConfirmedMarketClosureDate("2018-12-31")).toBe(true);
    expect(isConfirmedMarketClosureDate("2019-05-03")).toBe(true);
    expect(isConfirmedMarketClosureDate("2020-01-31")).toBe(true);
    expect(isConfirmedMarketClosureDate("2024-02-09")).toBe(true);
    expect(isConfirmedMarketClosureDate("2025-02-03")).toBe(true);
    expect(isConfirmedMarketClosureDate("2026-10-07")).toBe(true);
    expect(isConfirmedMarketClosureDate("2025-02-05")).toBe(false);
  });

  it("2018 年诊断同时公开年度安排与跨年元旦补充公告", () => {
    expect(
      marketCalendarDiagnostics().find((item) => item.year === 2018)?.source,
    ).toContain("c_20171222_4438363.shtml");
    expect(
      marketCalendarDiagnostics().find((item) => item.year === 2018)?.source,
    ).toContain("c_20181220_4696473.shtml");
  });

  it("官方安排未发布前不猜测 2027 年工作日休市", () => {
    expect(isConfirmedMarketClosureDate("2027-02-08")).toBe(false);
    expect(isConfirmedMarketClosureDate("2027-02-07")).toBe(true);
  });

  it("公开年度来源诊断：已发布年度 official、未发布年度待更新", () => {
    expect(
      marketCalendarDiagnostics().find((item) => item.year === 2026),
    ).toMatchObject({
      status: "official",
      source: expect.stringContaining("sse.com.cn"),
    });
    expect(
      marketCalendarDiagnostics().find((item) => item.year === 2027),
    ).toMatchObject({
      status: "pending_official_schedule",
      source: null,
    });
    expect(
      marketCalendarDiagnostics(
        new Date("2028-01-10T08:00:00Z"),
      ).find((item) => item.year === 2028),
    ).toEqual({
      year: 2028,
      status: "pending_official_schedule",
      source: null,
    });
  });

  it("节假日期间的请求上界回退到最近候选交易日", () => {
    expect(
      latestWeekdayCandidate(new Date("2025-02-03T08:00:00Z")),
    ).toBe("2025-01-27");
    expect(
      isConfirmedMarketClosureRange("2025-01-28", "2025-02-04"),
    ).toBe(true);
  });
});

describe("expectedTradingDatesWithCoverage", () => {
  it("2016—2026 请求由逐年官方日历完整覆盖", () => {
    const coverage = expectedTradingDatesWithCoverage("2016-01-01", "2026-12-31");
    expect(coverage.officialYears).toEqual([
      2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026,
    ]);
    expect(coverage.uncoveredYears).toEqual([]);
  });

  /**
   * 发布覆盖范围回归。
   *
   * 最大回测年限来自 shared/product-policy.json（脚本与常量共用），
   * 起始年按"当前年度 − 最大年限"计算，不再把 2026 写死：跨年后本用例仍然
   * 验证同一条策略，而不会因为年份过期变成永远通过的空断言。
   */
  it("当前年度最大回测区间与官方日历覆盖一致", () => {
    const currentYear = Number(currentMarketDate().slice(0, 4));
    const maxBacktestYears = Math.max(...BACKTEST_RANGE_YEARS);
    expect(maxBacktestYears).toBe(MAX_BACKTEST_YEARS);
    const minBacktestYear = currentYear - maxBacktestYears;
    const coverage = expectedTradingDatesWithCoverage(
      `${minBacktestYear}-01-01`,
      `${currentYear}-12-31`,
    );
    if (coverage.officialYears.includes(currentYear)) {
      expect(coverage.uncoveredYears).toEqual([]);
      expect(coverage.officialYears[0]).toBe(minBacktestYear);
    } else {
      // 当前年度官方休市安排尚未发布时，必须明确报告缺口而不是静默通过。
      expect(coverage.uncoveredYears).toContain(currentYear);
    }
  });

  it("只覆盖正式日历年份时 uncoveredYears 为空", () => {
    const coverage = expectedTradingDatesWithCoverage("2024-01-01", "2026-12-31");
    expect(coverage.uncoveredYears).toEqual([]);
    expect(coverage.officialYears).toEqual([2024, 2025, 2026]);
  });

  it("expectedTradingDates 包含所有正式日历年份的交易日", () => {
    const coverage = expectedTradingDatesWithCoverage("2023-06-01", "2024-01-31");
    expect(coverage.uncoveredYears).toEqual([]);
    expect(coverage.officialYears).toEqual([2023, 2024]);
    expect(coverage.expectedTradingDates.some((d) => d.startsWith("2023"))).toBe(true);
    expect(coverage.expectedTradingDates.some((d) => d.startsWith("2024"))).toBe(true);
  });

  it("产品支持范围以前的请求仍明确报告未覆盖年份", () => {
    const coverage = expectedTradingDatesWithCoverage("2010-01-01", "2010-12-31");
    expect(coverage.officialYears).toEqual([]);
    expect(coverage.uncoveredYears).toEqual([2010]);
    expect(coverage.expectedTradingDates).toEqual([]);
  });

  it("非法区间返回空覆盖信息", () => {
    const coverage = expectedTradingDatesWithCoverage("2026-12-31", "2026-01-01");
    expect(coverage).toEqual({
      expectedTradingDates: [],
      officialYears: [],
      uncoveredYears: [],
    });
  });
});

describe("前端可用的年度休市日", () => {
  it("展开官方休市区间，供日期选择器与后端规则保持一致", () => {
    const closures = confirmedClosuresInYear(2026);
    expect(closures).toContain("2026-01-01");
    expect(closures).toContain("2026-10-05");
    // 区间按天展开，不是只返回区间端点。
    expect(closures.filter((date) => date.startsWith("2026-10-")).length).toBeGreaterThan(1);
    // 升序且不重复。
    expect([...closures].sort()).toEqual(closures);
    expect(new Set(closures).size).toBe(closures.length);
  });

  it("尚未发布官方安排的年度返回空数组，不猜测休市日", () => {
    expect(confirmedClosuresInYear(2027)).toEqual([]);
  });
});
