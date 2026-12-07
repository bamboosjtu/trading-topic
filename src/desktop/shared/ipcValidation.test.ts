import { describe, expect, it } from "vitest";
import { AppError, toApiErrorPayload } from "./apiError";
import {
  assertBacktestWorkspaceState,
  assertDeleteInterruptionInput,
  assertIncomeCalendarQuery,
  assertLedgerEntryInput,
  assertLedgerQuery,
  assertTradingInterruptionInput,
} from "./ipcValidation";

function expectValidationError(run: () => unknown, hint: string) {
  try {
    run();
  } catch (error) {
    expect(error).toBeInstanceOf(AppError);
    expect((error as AppError).code).toBe("VALIDATION");
    expect((error as AppError).message).toContain(hint);
    return;
  }
  throw new Error("预期抛出校验错误，但调用成功了");
}

describe("IPC 参数校验", () => {
  it("流水查询拒绝非法分页、日期与枚举", () => {
    expect(assertLedgerQuery({ page: 1, pageSize: 20 })).toEqual({
      page: 1,
      pageSize: 20,
    });
    expectValidationError(
      () => assertLedgerQuery({ page: 1, pageSize: 30 }),
      "分页大小",
    );
    expectValidationError(
      () => assertLedgerQuery({ page: 0, pageSize: 20 }),
      "页码",
    );
    expectValidationError(
      () => assertLedgerQuery({ page: 1, pageSize: 20, startDate: "2026-02-30" }),
      "开始日期",
    );
    expectValidationError(
      () => assertLedgerQuery({ page: 1, pageSize: 20, entryTypes: ["unknown"] }),
      "流水类型",
    );
  });

  it("收益日历查询只接受 YYYY-MM 与已知 scope", () => {
    expect(
      assertIncomeCalendarQuery({ month: "2026-07", scope: "all" }),
    ).toEqual({ month: "2026-07", scope: "all" });
    expectValidationError(
      () => assertIncomeCalendarQuery({ month: "2026-13", scope: "all" }),
      "月份",
    );
    expectValidationError(
      () => assertIncomeCalendarQuery({ month: "2026-07", scope: "team" }),
      "统计范围",
    );
  });

  it("流水录入校验业务日期、代码与数值类型", () => {
    expect(
      assertLedgerEntryInput({
        type: "buy",
        businessDate: "2026-07-20",
        symbol: "600519",
        price: 1_500.5,
        quantity: 100,
      }),
    ).toMatchObject({ type: "buy", symbol: "600519" });
    expectValidationError(
      () => assertLedgerEntryInput({ type: "buy", businessDate: "2026/07/20" }),
      "业务日期",
    );
    expectValidationError(
      () => assertLedgerEntryInput({ type: "buy", businessDate: "2026-07-20", symbol: "60051" }),
      "6 位数字",
    );
    expectValidationError(
      () => assertLedgerEntryInput({ type: "buy", businessDate: "2026-07-20", price: "1.5" }),
      "价格",
    );
  });

  it("停复牌证据校验日期顺序与原因枚举", () => {
    expect(
      assertTradingInterruptionInput({
        symbol: "601398",
        startDate: "2026-07-01",
        endDate: "2026-07-03",
        reason: "suspension",
        source: "announcement",
      }),
    ).toMatchObject({ symbol: "601398", reason: "suspension" });
    expectValidationError(
      () =>
        assertTradingInterruptionInput({
          symbol: "601398",
          startDate: "2026-07-05",
          endDate: "2026-07-03",
          reason: "suspension",
          source: "announcement",
        }),
      "不能晚于",
    );
    expectValidationError(
      () =>
        assertDeleteInterruptionInput({
          symbol: "601398",
          startDate: "2026-07-01",
          endDate: "2026-07-03",
          reason: "halt",
        }),
      "停复牌原因",
    );
  });

  it("工作区保存校验图表枚举与请求结构", () => {
    const state = {
      request: {
        symbols: ["600519"],
        startDate: "2021-07-25",
        endDate: "2026-07-24",
        monthlyAmount: 1_000,
        buyDay: 1,
      },
      chartMetric: "kline",
      candlePeriod: "day",
      chartSymbol: "600519",
      updatedAt: "2026-07-25T00:00:00.000Z",
    };
    expect(assertBacktestWorkspaceState(state)).toMatchObject({
      chartMetric: "kline",
    });
    expectValidationError(
      () => assertBacktestWorkspaceState({ ...state, chartMetric: "volume" }),
      "图表指标",
    );
    expectValidationError(
      () =>
        assertBacktestWorkspaceState({
          ...state,
          request: { ...state.request, symbols: [] },
        }),
      "回测标的",
    );
  });
});

describe("错误信封", () => {
  it("AppError 保留错误码，普通异常退化为 INTERNAL", () => {
    expect(toApiErrorPayload(new AppError("NOT_FOUND", "找不到回测试验"))).toEqual({
      code: "NOT_FOUND",
      message: "找不到回测试验",
    });
    expect(toApiErrorPayload(new Error("数据库忙"))).toEqual({
      code: "INTERNAL",
      message: "数据库忙",
    });
    expect(toApiErrorPayload("字符串错误")).toEqual({
      code: "INTERNAL",
      message: "字符串错误",
    });
  });
});
