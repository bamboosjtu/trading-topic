// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RouteErrorBoundary } from "./RouteErrorBoundary";

function Boom(): JSX.Element {
  throw new Error("子组件渲染失败");
}

describe("RouteErrorBoundary", () => {
  beforeEach(() => {
    // React 会把被边界捕获的错误打印到 stderr，测试中静默掉。
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("捕获子组件异常并显示可恢复错误页", () => {
    render(
      <MemoryRouter initialEntries={["/boom"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <RouteErrorBoundary>
          <Routes>
            <Route path="/boom" element={<Boom />} />
          </Routes>
        </RouteErrorBoundary>
      </MemoryRouter>,
    );
    expect(screen.getByText("页面渲染失败")).toBeTruthy();
    expect(screen.getByText("子组件渲染失败")).toBeTruthy();
    expect(screen.getByRole("button", { name: "重新加载" })).toBeTruthy();
  });
});
