import type { BacktestWorkspaceState } from "../../shared/contracts";
import { assertBacktestRequest } from "./analysis";

/** 仅修复本机草稿失效的图表选择，外部备份必须原样通过校验。 */
export function alignChartSymbol(state: BacktestWorkspaceState): BacktestWorkspaceState {
  const { symbols } = state.request;
  return symbols.includes(state.chartSymbol) ? state : { ...state, chartSymbol: symbols[0] };
}

export function assertWorkspace(
  workspace: BacktestWorkspaceState | null,
  hasExperiment: (id: string) => boolean,
): void {
  if (workspace === null) return;
  if (!workspace || typeof workspace !== "object") throw new Error("工作区结构非法");
  assertBacktestRequest(workspace.request);
  if (
    !["kline", "return", "drawdown"].includes(workspace.chartMetric) ||
    !["day", "week", "month"].includes(workspace.candlePeriod) ||
    !workspace.request.symbols.includes(workspace.chartSymbol) ||
    typeof workspace.updatedAt !== "string" || !Number.isFinite(Date.parse(workspace.updatedAt)) ||
    (workspace.activeExperimentId !== undefined &&
      (typeof workspace.activeExperimentId !== "string" || !hasExperiment(workspace.activeExperimentId)))
  ) {
    throw new Error("工作区字段或实验引用非法");
  }
}
