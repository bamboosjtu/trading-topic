import { daysBetween } from "./dateUtils";

export function roundMoney(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

export function xirr(
  cashflows: Array<{ date: string; amount: number }>,
): number | null {
  const byDate = new Map<string, number>();
  for (const { date, amount } of cashflows) {
    byDate.set(date, (byDate.get(date) ?? 0) + amount);
  }
  const flows = [...byDate].filter(([, amount]) => amount !== 0)
    .sort(([left], [right]) => left.localeCompare(right));
  if (
    flows.length < 2 ||
    !flows.some(([, amount]) => amount < 0) ||
    !flows.some(([, amount]) => amount > 0)
  ) {
    return null;
  }

  if (flows.reduce((sum, [, amount]) => sum + amount, 0) === 0) return 0;
  const start = flows[0][0];
  const valueAt = (rate: number): number =>
    flows.reduce(
      (sum, [date, amount]) =>
        sum +
        amount / (1 + rate) ** (daysBetween(start, date) / 365.25),
      0,
    );

  let low = -0.9999;
  let high = 1;
  let lowValue = valueAt(low);
  let highValue = valueAt(high);
  for (let i = 0; i < 24 && lowValue * highValue > 0; i += 1) {
    high *= 2;
    highValue = valueAt(high);
  }
  if (!Number.isFinite(lowValue) || !Number.isFinite(highValue)) return null;
  if (lowValue * highValue > 0) return null;

  for (let i = 0; i < 120; i += 1) {
    const middle = (low + high) / 2;
    const middleValue = valueAt(middle);
    if (Math.abs(middleValue) < 1e-7) return middle;
    if (lowValue * middleValue <= 0) {
      high = middle;
      highValue = middleValue;
    } else {
      low = middle;
      lowValue = middleValue;
    }
  }
  return (low + high) / 2;
}

interface DrawdownProfile {
  maxDrawdown: number;
  maxDrawdownPeakDate: string | null;
  maxDrawdownTroughDate: string | null;
  longestDrawdownMonths: number;
  longestDrawdownStart: string | null;
  longestDrawdownEnd: string | null;
  longestDrawdownRecovered: boolean;
}

export function drawdownProfile(
  points: Array<{ date: string; value: number }>,
): DrawdownProfile {
  // 无回撤场景：单交易日、净值单调上涨、净值始终未跌破前高。
  // 字段统一使用 null 表达“无此日期”，避免空字符串带来的语义歧义。
  const emptyProfile: DrawdownProfile = {
    maxDrawdown: 0,
    maxDrawdownPeakDate: null,
    maxDrawdownTroughDate: null,
    longestDrawdownMonths: 0,
    longestDrawdownStart: null,
    longestDrawdownEnd: null,
    longestDrawdownRecovered: true,
  };
  if (!points.length) {
    return emptyProfile;
  }

  let peakIndex = 0;
  let deepestPeakIndex = 0;
  let troughIndex = 0;
  let maxDrawdown = 0;

  let activeDrawdownStartIndex: number | null = null;
  let longestDrawdownStartIndex: number | null = null;
  let longestDrawdownEndIndex: number | null = null;
  let longestDrawdownDays = -1;
  let longestDrawdownRecovered = true;

  const recordDrawdownPeriod = (
    startIndex: number,
    endIndex: number,
    recovered: boolean,
  ) => {
    const duration = daysBetween(
      points[startIndex].date,
      points[endIndex].date,
    );
    if (duration > longestDrawdownDays) {
      longestDrawdownDays = duration;
      longestDrawdownStartIndex = startIndex;
      longestDrawdownEndIndex = endIndex;
      longestDrawdownRecovered = recovered;
    }
  };

  for (let index = 1; index < points.length; index += 1) {
    if (points[index].value >= points[peakIndex].value) {
      if (activeDrawdownStartIndex !== null) {
        recordDrawdownPeriod(activeDrawdownStartIndex, index, true);
        activeDrawdownStartIndex = null;
      }
      peakIndex = index;
      continue;
    }

    if (activeDrawdownStartIndex === null) {
      activeDrawdownStartIndex = peakIndex;
    }
    const drawdown = points[index].value / points[peakIndex].value - 1;
    if (drawdown < maxDrawdown) {
      maxDrawdown = drawdown;
      deepestPeakIndex = peakIndex;
      troughIndex = index;
    }
  }

  if (activeDrawdownStartIndex !== null) {
    recordDrawdownPeriod(
      activeDrawdownStartIndex,
      points.length - 1,
      false,
    );
  }

  if (maxDrawdown === 0) {
    return emptyProfile;
  }

  const longestDrawdownStart =
    longestDrawdownStartIndex === null
      ? null
      : points[longestDrawdownStartIndex].date;
  const longestDrawdownEnd =
    longestDrawdownEndIndex === null
      ? null
      : points[longestDrawdownEndIndex].date;
  return {
    maxDrawdown,
    maxDrawdownPeakDate: points[deepestPeakIndex].date,
    maxDrawdownTroughDate: points[troughIndex].date,
    longestDrawdownMonths: Math.max(
      0,
      Math.round(longestDrawdownDays / 30.4375),
    ),
    longestDrawdownStart,
    longestDrawdownEnd,
    longestDrawdownRecovered,
  };
}
