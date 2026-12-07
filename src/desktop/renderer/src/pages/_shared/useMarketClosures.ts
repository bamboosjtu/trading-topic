import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";

/**
 * 当前年度已确认的法定休市日集合。
 *
 * 与后端共用 `diagnostics` 查询缓存，日期选择器据此禁用节假日，
 * 而不是只拦周末、提交后再由后端拒绝。
 */
export function useMarketClosures(): ReadonlySet<string> {
  const diagnostics = useQuery({
    queryKey: queryKeys.diagnostics,
    queryFn: api.getDiagnostics,
    staleTime: 60 * 60 * 1000,
  });
  return useMemo(
    () => new Set(diagnostics.data?.currentYearClosures ?? []),
    [diagnostics.data],
  );
}
