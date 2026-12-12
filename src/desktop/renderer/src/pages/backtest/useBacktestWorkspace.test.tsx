// @vitest-environment jsdom
import { act, render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Form } from "antd";
import type { FormInstance } from "antd";
import { afterEach, expect, it, vi } from "vitest";
import { api, type BacktestRequest, type BacktestWorkspaceState } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { useBacktestWorkspace, waitForWorkspaceWrites } from "./useBacktestWorkspace";

afterEach(() => vi.restoreAllMocks());

it("切页时串行冲刷编辑，返回页面不使用旧缓存或覆盖恢复后的新账本", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000 } } });
  let disk: BacktestWorkspaceState = {
    request: { symbols: ["601398"], monthlyAmount: 1000, startDate: "2026-01-01",
      endDate: "2026-07-01", buyDay: 1 },
    chartSymbol: "601398", chartMetric: "return", candlePeriod: "day",
    updatedAt: "2026-07-01T03:00:00Z",
  };
  const read = vi.spyOn(api, "getBacktestWorkspace").mockImplementation(async () => disk);
  vi.spyOn(api, "saveBacktestWorkspace").mockImplementation(async (state) => { disk = state; });
  const restore = vi.fn();
  let form: FormInstance<BacktestRequest>;
  function Workspace() {
    const [instance] = Form.useForm<BacktestRequest>();
    form = instance;
    useBacktestWorkspace({
      form: instance, activeExperimentId: undefined, chartSymbol: "601398", chartMetric: "return",
      candlePeriod: "day", rangePreset: "custom", onRestore: restore,
    });
    return <Form form={instance} component={false} initialValues={{ symbols: [], monthlyAmount: 0 }}>
      <Form.Item name="symbols" noStyle><input /></Form.Item>
      <Form.Item name="monthlyAmount" noStyle><input /></Form.Item>
    </Form>;
  }
  const mount = () => render(
    <QueryClientProvider client={client}><Workspace /></QueryClientProvider>,
  );
  const first = mount();
  await waitFor(() => expect(restore).toHaveBeenCalledTimes(1));
  act(() => form.setFieldsValue({ monthlyAmount: 2000, symbols: ["600036"] }));
  first.unmount();
  const second = mount();
  await waitFor(() => expect(restore).toHaveBeenCalledTimes(2));
  expect(disk.request.monthlyAmount).toBe(2000);
  expect(disk.chartSymbol).toBe("600036");
  expect(client.getQueryData(queryKeys.backtestWorkspace)).toEqual(disk);
  second.unmount();
  await waitForWorkspaceWrites(client);
  disk = { ...disk, request: { ...disk.request, monthlyAmount: 3000 } };
  const third = mount();
  await waitFor(() => expect(restore).toHaveBeenCalledTimes(3));
  expect(restore).toHaveBeenLastCalledWith(disk);
  expect(read).toHaveBeenCalledTimes(3);
  third.unmount();
  await waitForWorkspaceWrites(client);
  expect(disk.request.monthlyAmount).toBe(3000);
  client.clear();
});
