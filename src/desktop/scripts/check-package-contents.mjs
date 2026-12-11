import { existsSync, rmSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import asar from "@electron/asar";

/**
 * 打包产物内容门禁。
 *
 * 只构建 `--dir`（win-unpacked）而不制作 portable EXE，避免 CI 依赖 NSIS 下载；
 * 校验三类内容：
 * 1. 应用可执行文件与 asar；
 * 2. Electron / Chromium 许可文件确实随包分发（合规要求）；
 * 3. asar 内包含 main/preload/renderer 与第三方许可，原生模块被解包。
 */
const desktopDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
const relativeOutput = `release/package-check-${stamp}`;
const outputDirectory = join(desktopDirectory, relativeOutput);
const electronBuilderCli = join(
  desktopDirectory,
  "node_modules",
  "electron-builder",
  "cli.js",
);

const build = spawnSync(
  process.execPath,
  [
    electronBuilderCli,
    "--win",
    "--dir",
    "--x64",
    `--config.directories.output=${relativeOutput}`,
  ],
  { cwd: desktopDirectory, stdio: "inherit", windowsHide: true },
);
if (build.error) throw build.error;
if (build.status !== 0) {
  console.error("打包（--dir）失败，未生成可检查的产物");
  process.exit(build.status ?? 1);
}

const unpacked = join(outputDirectory, "win-unpacked");
const problems = [];

function requireFile(relativePath, minBytes) {
  const target = join(unpacked, relativePath);
  if (!existsSync(target)) {
    problems.push(`缺少 ${relativePath}`);
    return;
  }
  const size = statSync(target).size;
  if (size < minBytes) {
    problems.push(`${relativePath} 过小（${size} 字节）`);
  }
}

requireFile("investment_research.exe", 1_000_000);
requireFile("LICENSE.electron.txt", 1_000);
requireFile("LICENSES.chromium.html", 10_000);
requireFile("resources/app.asar", 100_000);

const appAsarUnpacked = join(unpacked, "resources", "app.asar.unpacked");
const sqliteUnpacked = join(
  appAsarUnpacked,
  "node_modules",
  "better-sqlite3",
);
if (!existsSync(sqliteUnpacked)) {
  problems.push("better-sqlite3 未解包到 app.asar.unpacked");
} else {
  if (!["prebuilds/win32-x64.node", "build/Release/better_sqlite3.node"]
    .some(name => existsSync(join(sqliteUnpacked, name)))) {
    problems.push("app.asar.unpacked 缺少 Windows x64 的 better-sqlite3 原生模块");
  }
}

/** asar 在 Windows 上返回反斜杠路径，统一成 POSIX 形式再比较。 */
function normalizeAsarEntry(entry) {
  return entry.replace(/\\/g, "/").replace(/^\/+/, "");
}

const asarPath = join(unpacked, "resources", "app.asar");
if (existsSync(asarPath)) {
  const entries = new Set(asar.listPackage(asarPath).map(normalizeAsarEntry));
  if ([...entries].some(entry => /^node_modules\/better-sqlite3\/build\/(Debug|Release)\/obj(?:\/|$)/.test(entry))) {
    problems.push("app.asar 包含 SQLite 编译中间文件，可能导致深目录解压失败");
  }
  for (const required of [
    "out/main/main.js",
    "out/main/backupRestoreWorker.js",
    "node_modules/@streamparser/json/dist/cjs/index.js",
    "out/preload/preload.js",
    "out/renderer/index.html",
    "THIRD_PARTY_NOTICES.md",
  ]) {
    if (!entries.has(required)) problems.push(`app.asar 缺少 ${required}`);
  }
}

if (problems.length) {
  console.error("打包内容门禁失败：");
  for (const problem of problems) console.error(`  - ${problem}`);
  console.error(`产物保留在 ${outputDirectory} 便于排查`);
  process.exit(1);
}

console.log(
  `打包内容门禁通过：可执行文件、Electron/Chromium 许可、asar 入口与 better-sqlite3 解包均存在（${relativeOutput}）`,
);
rmSync(outputDirectory, { recursive: true, force: true });
