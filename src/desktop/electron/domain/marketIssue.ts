import type { MarketDataIssue } from "../../shared/contracts";
import { validDate } from "./dateUtils";

/** 覆盖缓存和 JSON 恢复共用同一套缺口证据规则。 */
export function isMarketIssue(value: unknown): value is MarketDataIssue {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const issue = value as Partial<MarketDataIssue>;
  const { date, endDate, missingDates, classification } = issue;
  if (
    !["invalid_ohlcv", "invalid_date", "duplicate", "gap"].includes(issue.type ?? "") ||
    !["warning", "error"].includes(issue.severity ?? "") ||
    typeof issue.message !== "string" || !issue.message.trim() ||
    (date !== undefined && (typeof date !== "string" || !validDate(date))) ||
    (endDate !== undefined && (typeof endDate !== "string" || !date || !validDate(endDate) || endDate < date)) ||
    (classification !== undefined && ![
      "cross_provider_common_gap", "single_provider_gap", "head_truncation", "tail_incomplete",
    ].includes(classification))
  ) return false;
  if (missingDates === undefined) return endDate === undefined;
  return Array.isArray(missingDates) && missingDates.length > 0 &&
    missingDates[0] === date && missingDates.at(-1) === (endDate ?? date) &&
    missingDates.every((day, index) =>
      typeof day === "string" && validDate(day) && (!index || day > missingDates[index - 1]),
    );
}
