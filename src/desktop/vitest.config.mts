import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    coverage: {
      provider: "v8",
      reporter: ["text-summary", "json-summary"],
      // 覆盖率只统计"逻辑层"：领域、数据适配、用例服务、存储、IPC 与共享契约，
      // 以及渲染侧的请求/Hook/纯模型。页面组件与主进程入口不在其中，避免用
      // 百分数掩盖没有测试的 UI。
      include: [
        "electron/domain/**/*.ts",
        "electron/data/**/*.ts",
        "electron/services/**/*.ts",
        "electron/storage/**/*.ts",
        "electron/ipc/**/*.ts",
        "shared/**/*.ts",
        "renderer/src/api/**/*.ts",
        "renderer/src/pages/_shared/**/*.ts",
        "renderer/src/pages/backtest/**/*.ts",
      ],
      exclude: [
        "**/*.test.ts",
        "**/*.test.tsx",
        "**/*.d.ts",
        // 纯类型文件没有可执行语句。
        "shared/contracts.ts",
      ],
      thresholds: {
        lines: 78,
        statements: 78,
        functions: 80,
        branches: 74,
      },
    },
    projects: [
      {
        test: {
          name: "unit",
          include: [
            "electron/domain/**/*.test.ts",
            "electron/ipc/**/*.test.ts",
            "electron/services/**/*.unit.test.ts",
            "shared/**/*.test.ts",
            "renderer/src/**/*.test.{ts,tsx}",
            "scripts/**/*.test.mjs",
          ],
        },
      },
      {
        test: {
          name: "contract",
          include: ["electron/data/**/*.test.ts"],
          exclude: ["electron/data/**/*.smoke.test.ts"],
        },
      },
      {
        test: {
          name: "integration",
          include: [
            "electron/services/**/*.test.ts",
            "electron/storage/**/*.test.ts",
            "electron/export/**/*.test.ts",
          ],
          exclude: ["electron/services/**/*.unit.test.ts"],
        },
      },
      {
        test: {
          name: "smoke",
          include: ["electron/data/**/*.smoke.test.ts"],
        },
      },
    ],
  },
});
