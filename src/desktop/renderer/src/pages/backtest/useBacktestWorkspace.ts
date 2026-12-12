import { queryKeys } from "../../api/queryKeys";
import { useCallback, useEffect, useRef, useState } from "react";
import { Form } from "antd";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import type {
  BacktestCandlePeriod,
  BacktestChartMetric,
  BacktestRequest,
  BacktestWorkspaceState,
} from "../../api/client";
import { api } from "../../api/client";
import type { BacktestRangePreset } from "./dateUtils";

// 切换页面会销毁 Hook，未完成的保存必须由同一 QueryClient 串行接续。
const writes = new WeakMap<QueryClient, Promise<void>>();

export function waitForWorkspaceWrites(client: QueryClient): Promise<void> {
  return writes.get(client) ?? Promise.resolve();
}

interface UseBacktestWorkspaceOptions {
  form: FormInstance<BacktestRequest>;
  activeExperimentId: string | undefined;
  chartMetric: BacktestChartMetric;
  candlePeriod: BacktestCandlePeriod;
  chartSymbol: string;
  rangePreset: BacktestRangePreset;
  onRestore: (state: BacktestWorkspaceState) => void;
}

export function useBacktestWorkspace({
  form,
  activeExperimentId,
  chartMetric,
  candlePeriod,
  chartSymbol,
  rangePreset,
  onRestore,
}: UseBacktestWorkspaceOptions) {
  const [restored, setRestored] = useState(false);
  const [usingDefaultWorkspace, setUsingDefaultWorkspace] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const client = useQueryClient();
  const pendingState = useRef<BacktestWorkspaceState | null>(null);
  const lastQueued = useRef<string | null>(null);
  const mounted = useRef(true);
  const formValues = Form.useWatch([], form) as BacktestRequest | undefined;
  const workspace = useQuery({
    queryKey: queryKeys.backtestWorkspace,
    refetchOnMount: "always",
    queryFn: async () => {
      await waitForWorkspaceWrites(client);
      return api.getBacktestWorkspace();
    },
  });

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (restored || !workspace.isSuccess || workspace.isFetching) return;
    if (workspace.data) {
      form.setFieldsValue(workspace.data.request);
      onRestore(workspace.data);
    }
    setRestored(true);
  }, [form, onRestore, restored, workspace.data, workspace.isSuccess, workspace.isFetching]);

  const persist = useCallback(async (): Promise<void> => {
    const state = pendingState.current;
    if (!state) return;
    // updatedAt 每次渲染都不同，比较时排除它，避免相同内容反复写盘。
    const signature = JSON.stringify({ ...state, updatedAt: "" });
    if (signature === lastQueued.current) return;
    lastQueued.current = signature;
    const write = waitForWorkspaceWrites(client)
      .then(() => api.saveBacktestWorkspace(state))
      .then(() => {
        client.setQueryData(queryKeys.backtestWorkspace, state);
        if (mounted.current) setSaveError(null);
      })
      .catch((error: unknown) => {
        if (lastQueued.current === signature) lastQueued.current = null;
        const reason = error instanceof Error ? error.message : String(error);
        if (mounted.current) setSaveError(`工作区未能保存：${reason}`);
      });
    writes.set(client, write);
    await write;
  }, [client]);

  useEffect(() => {
    if (!restored || !formValues?.symbols?.length) {
      pendingState.current = null;
      return;
    }
    const request = form.getFieldsValue(true);
    pendingState.current = {
      request: {
        ...request,
        rangeYears: rangePreset === "custom" ? undefined : rangePreset,
      },
      chartMetric,
      candlePeriod,
      chartSymbol: request.symbols.includes(chartSymbol) ? chartSymbol : request.symbols[0],
      activeExperimentId,
      updatedAt: new Date().toISOString(),
    };
    const timer = window.setTimeout(() => {
      void persist();
    }, 300);
    return () => window.clearTimeout(timer);
  }, [
    activeExperimentId,
    candlePeriod,
    chartMetric,
    chartSymbol,
    form,
    formValues,
    persist,
    rangePreset,
    restored,
  ]);

  // 卸载（切换页面/关闭窗口）时立即冲刷最后一次编辑，而不是丢弃 300ms 窗口。
  useEffect(
    () => () => {
      void persist();
    },
    [persist],
  );

  const loadError =
    workspace.isError && !usingDefaultWorkspace
      ? workspace.error instanceof Error
        ? workspace.error.message
        : String(workspace.error)
      : null;

  return {
    restored,
    loading: workspace.isLoading,
    loadError,
    retrying: workspace.isFetching,
    saveError,
    retryLoad: () => {
      setUsingDefaultWorkspace(false);
      setRestored(false);
      void workspace.refetch();
    },
    useDefaultWorkspace: () => {
      setUsingDefaultWorkspace(true);
      setRestored(true);
    },
    clearSaveError: () => setSaveError(null),
  };
}
