import { queryKeys } from "../../api/queryKeys";
import { useCallback, useEffect, useRef, useState } from "react";
import { Form } from "antd";
import { useQuery } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import type {
  BacktestCandlePeriod,
  BacktestChartMetric,
  BacktestRequest,
  BacktestWorkspaceState,
} from "../../api/client";
import { api } from "../../api/client";
import type { BacktestRangePreset } from "./dateUtils";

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
  // 自动保存的写入队列：同一时刻只允许一次 IPC 在途，期间的新状态合并为
  // "稍后再存一次"，避免迟到的旧请求覆盖新编辑；卸载时冲刷未落盘的编辑。
  const pendingState = useRef<BacktestWorkspaceState | null>(null);
  const lastSavedSignature = useRef<string | null>(null);
  const saveInFlight = useRef(false);
  const saveAgain = useRef(false);
  const mounted = useRef(true);
  const formValues = Form.useWatch([], form) as BacktestRequest | undefined;
  const workspace = useQuery({
    queryKey: queryKeys.backtestWorkspace,
    queryFn: api.getBacktestWorkspace,
  });

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!workspace.isSuccess || restored) return;
    if (workspace.data) {
      form.setFieldsValue(workspace.data.request);
      onRestore(workspace.data);
    }
    setRestored(true);
  }, [form, onRestore, restored, workspace.data, workspace.isSuccess]);

  const persist = useCallback(async (): Promise<void> => {
    const state = pendingState.current;
    if (!state) return;
    // updatedAt 每次渲染都不同，比较时排除它，避免相同内容反复写盘。
    const signature = JSON.stringify({ ...state, updatedAt: "" });
    if (signature === lastSavedSignature.current) return;
    if (saveInFlight.current) {
      saveAgain.current = true;
      return;
    }
    saveInFlight.current = true;
    try {
      await api.saveBacktestWorkspace(state);
      lastSavedSignature.current = signature;
      if (mounted.current) setSaveError(null);
    } catch (error) {
      if (mounted.current) {
        const reason =
          error instanceof Error ? error.message : String(error);
        setSaveError(`工作区未能保存：${reason}`);
      }
    } finally {
      saveInFlight.current = false;
      if (saveAgain.current) {
        saveAgain.current = false;
        void persist();
      }
    }
  }, []);

  useEffect(() => {
    if (!restored || !formValues?.symbols?.length) return;
    const request = form.getFieldsValue(true);
    pendingState.current = {
      request: {
        ...request,
        rangeYears: rangePreset === "custom" ? undefined : rangePreset,
      },
      chartMetric,
      candlePeriod,
      chartSymbol,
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
