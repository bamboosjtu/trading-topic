import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// Windows 项目目录可能继承 Low 标签。让本地运行时使用独立临时目录，
// 保留原有 userData、工作目录、系统权限和 Chromium 沙箱。
export function localRuntime(executable, directory) {
  if (process.platform !== "win32") return executable;
  const runtime = join(directory, "runtime");
  cpSync(dirname(executable), runtime, { recursive: true });
  return join(runtime, "electron.exe");
}

function run() {
  const project = fileURLToPath(new URL("..", import.meta.url));
  const cli = join(project, "node_modules", "electron-vite", "bin", "electron-vite.js");
  const directory = mkdtempSync(join(tmpdir(), "dividend-desk-local-"));
  try {
    const env = { ...process.env };
    if (process.platform === "win32" && !env.ELECTRON_EXEC_PATH) {
      env.ELECTRON_EXEC_PATH = localRuntime(createRequire(import.meta.url)("electron"), directory);
    }
    const result = spawnSync(process.execPath, [cli, ...process.argv.slice(2)], {
      cwd: project, env, stdio: "inherit", windowsHide: true,
    });
    if (result.error) throw result.error;
    process.exitCode = result.status ?? 1;
  } finally {
    rmSync(directory, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) run();
