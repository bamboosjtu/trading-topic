import { expect, it } from "vitest";
import { checkUpcomingCalendar } from "./check-market-calendar.mjs";

it("上海时间进入十二月后，次年缺失或 pending 会触发监控", () => {
  const pending = [{ year: 2027, status: "pending_official_schedule" }];
  const december = new Date("2026-11-30T16:00:00Z");
  expect(() =>
    checkUpcomingCalendar(pending, new Date("2026-11-30T15:59:59Z")),
  ).not.toThrow();
  expect(() => checkUpcomingCalendar(pending, december)).toThrow("2027");
  expect(() => checkUpcomingCalendar([], december)).toThrow("2027");
  expect(() =>
    checkUpcomingCalendar([{ year: 2027, status: "official" }], december),
  ).not.toThrow();
});
