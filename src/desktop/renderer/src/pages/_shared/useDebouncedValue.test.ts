// @vitest-environment jsdom

import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useDebouncedValue } from "./useDebouncedValue";

describe("useDebouncedValue", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("在延迟窗口内保持旧值，只提交最后一次输入", () => {
    const { result, rerender } = renderHook(
      ({ value }: { value: string }) => useDebouncedValue(value, 300),
      { initialProps: { value: "600" } },
    );
    expect(result.current).toBe("600");

    rerender({ value: "600519" });
    expect(result.current).toBe("600");

    act(() => {
      vi.advanceTimersByTime(299);
    });
    expect(result.current).toBe("600");

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current).toBe("600519");
  });

  it("连续输入只触发一次更新，重置后的计时重新开始", () => {
    const { result, rerender } = renderHook(
      ({ value }: { value: string }) => useDebouncedValue(value, 200),
      { initialProps: { value: "a" } },
    );
    rerender({ value: "ab" });
    act(() => {
      vi.advanceTimersByTime(100);
    });
    rerender({ value: "abc" });
    act(() => {
      vi.advanceTimersByTime(199);
    });
    // 第二次输入重置了计时，199ms 时尚未提交。
    expect(result.current).toBe("a");
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current).toBe("abc");
  });
});
