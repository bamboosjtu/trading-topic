/**
 * 年度交易日历发布门禁。
 *
 * 除了"当前年度必须 official"之外，本脚本还负责：
 * - 拒绝无法解析或结构非法的年度文件（旧实现会静默丢弃解析失败的文件，
 *   导致门禁在文件损坏时反而更容易通过）；
 * - 校验 closures 是当年、升序、不重复的合法日期；
 * - 用 shared/product-policy.json 的 maxBacktestYears 计算最大回测区间，
 *   避免 15 这个数字在脚本、常量与测试里各写一份。
 */
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { join } from "node:path";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const calendarDir = join(ROOT, "electron", "data", "market-calendar");
const policyPath = join(ROOT, "shared", "product-policy.json");

const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

function fail(message) {
  throw new Error(message);
}

function readJson(filePath, label) {
  try {
    return JSON.parse(readFileSync(filePath, "utf8"));
  } catch (error) {
    fail(`${label} 解析失败：${error instanceof Error ? error.message : error}`);
  }
}

/** 校验单个年度文件的字段与 closures 结构。非 official 文件允许没有 closures。 */
export function validateCalendarFile(calendar, fileName) {
  if (!calendar || typeof calendar !== "object") {
    fail(`${fileName} 不是对象`);
  }
  if (!Number.isInteger(calendar.year)) {
    fail(`${fileName} 缺少合法的 year`);
  }
  const expectedYear = Number(fileName.slice(0, 4));
  if (calendar.year !== expectedYear) {
    fail(`${fileName} 的 year=${calendar.year} 与文件名不一致`);
  }
  if (calendar.status !== "official" && calendar.status !== "pending_official_schedule") {
    fail(`${fileName} 的 status 非法：${String(calendar.status)}`);
  }
  if (!Array.isArray(calendar.closures)) {
    fail(`${fileName} 缺少 closures 数组`);
  }
  if (calendar.status === "official" && calendar.closures.length === 0) {
    fail(`${fileName} 标记为 official 但没有任何休市区间`);
  }
  if (calendar.status === "pending_official_schedule") {
    if (calendar.closures.length !== 0) {
      fail(`${fileName} 尚未发布官方安排，不应提前写入休市日`);
    }
    return calendar;
  }
  if (typeof calendar.source !== "string" || !calendar.source) {
    fail(`${fileName} 缺少 official 来源`);
  }
  let previousEnd = "";
  for (const closure of calendar.closures) {
    if (!Array.isArray(closure) || closure.length !== 2) {
      fail(`${fileName} 的休市区间必须是 [开始日, 结束日]：${JSON.stringify(closure)}`);
    }
    const [start, end] = closure;
    for (const date of [start, end]) {
      if (typeof date !== "string" || !DATE_PATTERN.test(date)) {
        fail(`${fileName} 的休市日不是 YYYY-MM-DD：${String(date)}`);
      }
      if (!date.startsWith(String(calendar.year))) {
        fail(`${fileName} 的休市日 ${date} 不属于该年度`);
      }
    }
    if (start > end) {
      fail(`${fileName} 的休市区间开始日晚于结束日：${start}..${end}`);
    }
    if (previousEnd && start <= previousEnd) {
      fail(`${fileName} 的休市区间必须严格升序且不重叠：${start}..${end}`);
    }
    previousEnd = end;
  }
  return calendar;
}

export function checkUpcomingCalendar(calendars, now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit",
  }).formatToParts(now);
  const month = parts.find(part => part.type === "month").value;
  if (month !== "12") return;
  const nextYear = Number(parts.find(part => part.type === "year").value) + 1;
  if (!calendars.some(calendar => calendar.year === nextYear && calendar.status === "official")) {
    fail(`跨年提醒：${nextYear} 年交易日历缺少已录入的官方安排，请跟踪交易所公告并复查。`);
  }
}

function main() {
  const policy = readJson(policyPath, "产品策略文件");
  if (!Number.isInteger(policy.maxBacktestYears) || policy.maxBacktestYears <= 0) {
    fail("产品策略文件缺少合法的 maxBacktestYears");
  }
  const currentYear = Number(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
    }).format(new Date()),
  );
  const calendarFiles = readdirSync(calendarDir).filter((file) => file.endsWith(".json"));
  if (!calendarFiles.length) fail(`${calendarDir} 下没有年度日历文件`);

  const calendars = calendarFiles
    .sort()
    .map((fileName) => validateCalendarFile(readJson(join(calendarDir, fileName), fileName), fileName));

  const currentYearCalendar = calendars.find((calendar) => calendar.year === currentYear);
  if (!currentYearCalendar || currentYearCalendar.status !== "official") {
    fail(`${currentYear} 年交易日历尚未更新为官方安排，拒绝构建发布版本`);
  }
  console.log(`${currentYear} 年官方交易日历发布门禁通过`);

  const officialYears = calendars
    .filter((calendar) => calendar.status === "official")
    .map((calendar) => calendar.year)
    .sort((left, right) => left - right);
  const minBacktestYear = currentYear - policy.maxBacktestYears;
  const uncoveredYears = [];
  for (let year = minBacktestYear; year <= currentYear; year += 1) {
    if (!officialYears.includes(year)) uncoveredYears.push(year);
  }
  if (uncoveredYears.length) {
    fail(
      `产品支持 ${minBacktestYear}—${currentYear} 回测，但正式日历仅覆盖 ${formatRanges(officialYears)}，缺失 ${formatRanges(uncoveredYears)}`,
    );
  }
  console.log(
    `${minBacktestYear}—${currentYear} 最大回测区间官方交易日历覆盖门禁通过`,
  );
  if (process.argv.includes("--watch-next-year")) checkUpcomingCalendar(calendars);
}

function formatRanges(years) {
  const ranges = [];
  let start = years[0];
  let end = years[0];
  for (let index = 1; index < years.length; index += 1) {
    if (years[index] === end + 1) {
      end = years[index];
      continue;
    }
    ranges.push(start === end ? `${start}` : `${start}—${end}`);
    start = years[index];
    end = years[index];
  }
  ranges.push(start === end ? `${start}` : `${start}—${end}`);
  return ranges.join("、");
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main();
}
