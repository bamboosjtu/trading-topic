import { useEffect, useState } from "react";

/**
 * 输入防抖：只在用户停止输入后触发查询。
 *
 * 交易流水的关键字此前直接进 queryKey，输入 6 位代码就会触发 6 次 IPC。
 */
export function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}
