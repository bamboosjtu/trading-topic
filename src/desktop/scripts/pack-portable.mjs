import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { runElectronSmoke } from "./run-app-smoke.mjs";

const desktopDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const timestamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
const releaseDirectory = join(desktopDirectory, "release");
mkdirSync(releaseDirectory, { recursive: true });
const outputDirectory = mkdtempSync(join(releaseDirectory, `portable-build-${timestamp}-`));
const buildDirectory = join(outputDirectory, "build");
const electronBuilderCli = resolve(
  desktopDirectory,
  "node_modules",
  "electron-builder",
  "cli.js",
);

console.log(`便携包输出目录：${outputDirectory}`);

const result = spawnSync(
  process.execPath,
  [
    electronBuilderCli,
    "--win",
    "zip",
    "--x64",
    "--publish",
    "never",
    `--config.directories.output=${buildDirectory}`,
  ],
  {
    cwd: desktopDirectory,
    stdio: "inherit",
    windowsHide: true,
  },
);

if (result.error) throw result.error;
if (result.status !== 0) process.exit(result.status ?? 1);

const archives = readdirSync(buildDirectory, { withFileTypes: true })
  .filter(entry => entry.isFile() && entry.name.endsWith("-portable-x64.zip"));
if (archives.length !== 1) throw new Error(`未找到唯一的 x64 便携 ZIP：${buildDirectory}`);
const archive = join(outputDirectory, archives[0].name);
renameSync(join(buildDirectory, archives[0].name), archive);
rmSync(buildDirectory, { recursive: true, maxRetries: 5, retryDelay: 200 });
console.log(`已生成便携 ZIP：${archive}\n请全部解压到可写目录，双击其中的 dividend-desk.exe。`);

if (process.argv.includes("--smoke")) {
  const extracted = mkdtempSync(join(outputDirectory, "解压验证 "));
  try {
    const unpack = spawnSync("tar.exe", ["-xf", archive, "-C", extracted], { stdio: "inherit", windowsHide: true });
    if (unpack.error) throw unpack.error;
    if (unpack.status !== 0) throw new Error(`便携 ZIP 解压失败，退出码 ${unpack.status}`);
    await runElectronSmoke(join(extracted, "dividend-desk.exe"), extracted, true);
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  } finally {
    rmSync(extracted, { recursive: true, maxRetries: 5, retryDelay: 200 });
  }
}
