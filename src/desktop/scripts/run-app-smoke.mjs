import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * 应用启动冒烟：用真实 Electron 拉起构建后的应用，从 renderer 调用
 * health / diagnostics，验证 preload 注入、IPC 与 SQLite 的完整链路。
 *
 * 需要先执行 `npm run build`（依赖 out/renderer/index.html）。
 * 只读接口，不写入业务数据；main 进程在冒烟模式下不显示窗口。
 */
const desktopDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const rendererIndex = join(desktopDirectory, "out", "renderer", "index.html");
if (!existsSync(rendererIndex)) {
  console.error("未找到 out/renderer/index.html，请先执行 npm run build");
  process.exit(1);
}

const require = createRequire(import.meta.url);
const electronBinary = require("electron");
if (typeof electronBinary !== "string" || !existsSync(electronBinary)) {
  console.error("未找到 Electron 可执行文件，请先执行 npm install");
  process.exit(1);
}

const childEnv = { ...process.env, DESKTOP_APP_SMOKE: "1" };
// 某些自动化/IDE 环境会导出 ELECTRON_RUN_AS_NODE=1，让 Electron 以纯 Node
// 运行（require("electron") 返回二进制路径而不是 API）。冒烟必须清除它。
delete childEnv.ELECTRON_RUN_AS_NODE;

const child = spawn(electronBinary, ["."], {
  cwd: desktopDirectory,
  env: childEnv,
  stdio: ["ignore", "pipe", "pipe"],
  windowsHide: true,
});

let output = "";
const collect = (chunk) => {
  output += chunk.toString();
};
child.stdout.on("data", collect);
child.stderr.on("data", collect);

const timeout = setTimeout(() => {
  console.error("应用启动冒烟超时（90 秒）");
  child.kill();
}, 90_000);

child.on("exit", (code) => {
  clearTimeout(timeout);
  const ok = output.split("\n").find((line) => line.includes("APP_SMOKE_OK"));
  const failed = output.split("\n").find((line) => line.includes("APP_SMOKE_FAIL"));
  if (code === 0 && ok) {
    console.log(`应用启动冒烟通过：${ok.trim()}`);
    process.exit(0);
  }
  console.error("应用启动冒烟失败");
  if (failed) console.error(failed.trim());
  else console.error(output.trim().split("\n").slice(-20).join("\n"));
  process.exit(1);
});
