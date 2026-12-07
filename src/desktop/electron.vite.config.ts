import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: {
          main: resolve(__dirname, "electron/main.ts"),
          backupRestoreWorker: resolve(
            __dirname,
            "electron/backupRestoreWorker.ts",
          ),
        },
      },
    },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: { preload: resolve(__dirname, "electron/preload.ts") },
      },
    },
  },
  renderer: {
    root: resolve(__dirname, "renderer"),
    build: {
      // Electron 35 自带 Chromium 134，不需要为旧浏览器降级语法。
      // 目标设为 esnext 并改用 terser 压缩，可以跳过 Vite 的
      // `vite:esbuild-transpile` 后处理：该步骤会把 >1MB 的产物写入系统临时
      // 目录，在 Windows 上偶发因杀毒软件占用导致 "remove ...: Access is denied"
      // 而整次构建失败（本仓库曾复现三次）。
      target: "esnext",
      minify: "terser",
      terserOptions: {
        format: { comments: false },
      },
      rollupOptions: {
        input: { index: resolve(__dirname, "renderer/index.html") },
      },
    },
    resolve: {
      alias: {
        "@": resolve(__dirname, "renderer/src"),
      },
    },
    plugins: [react()],
  },
});
