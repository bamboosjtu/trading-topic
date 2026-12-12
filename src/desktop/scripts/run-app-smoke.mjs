import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { localRuntime } from "./local-electron.mjs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import extractZip from "extract-zip";

const desktopDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");

export async function extractPortableZip(archive, directory) {
  await extractZip(archive, { dir: resolve(directory) });
  const executable = join(directory, "investment_research.exe");
  if (!statSync(executable, { throwIfNoEntry: false })?.isFile()) {
    throw new Error("便携 ZIP 根目录缺少 investment_research.exe");
  }
  return executable;
}

export function checkSmokeResult({ code, signal, timedOut, result, output }) {
  if (!timedOut && code === 0 && result?.ok === true && typeof result.message === "string") {
    return result.message;
  }
  const status = code === null ? `signal=${signal}` : `exit=${code} (0x${(code >>> 0).toString(16).padStart(8, "0")})`;
  let detail = "未收到主进程的启动检查结果";
  if (timedOut) detail = "启动超时（90 秒）";
  else if (result && typeof result.message !== "string") detail = "主进程的启动检查结果缺少消息";
  else if (result?.ok === false) detail = result.message;
  else if (result?.ok === true) detail = `主进程报告检查通过，但进程退出异常：${result.message}`;
  const lines = [`应用启动冒烟失败：${status}，${detail}`];
  if (process.platform === "win32" && (code >>> 0) === 0x80000003 && !result) {
    lines.push("Electron 在返回结果前触发原生断点。请核对发布目录的 Windows 完整性标签与创建窗口站的权限。");
  }
  if (output.trim()) lines.push(output.trim().split(/\r?\n/).slice(-20).join("\n"));
  throw new Error(lines.join("\n"));
}

export function smokeLaunchOptions(directory, portable, environment = process.env) {
  const env = { ...environment, DESKTOP_APP_SMOKE: "1", DESKTOP_APP_SMOKE_DIR: directory };
  for (const name of Object.keys(env)) {
    if (["ELECTRON_RUN_AS_NODE", "ELECTRON_RENDERER_URL"].includes(name.toUpperCase())) delete env[name];
  }
  return { env, args: portable ? [] : [`--user-data-dir=${join(directory, "profile")}`, "."] };
}

export async function runElectronSmoke(executable, cwd, portable = false) {
  const directory = mkdtempSync(join(portable ? cwd : tmpdir(), "dividend-desk-smoke-"));
  try {
    const { env, args } = smokeLaunchOptions(directory, portable);
    const binary = portable ? executable : localRuntime(executable, directory);
    const child = spawn(binary, args, {
      cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
    });
    let output = "";
    for (const stream of [child.stdout, child.stderr]) {
      stream.setEncoding("utf8").on("data", chunk => { output = (output + chunk).slice(-16384); });
    }
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; child.kill(); }, 90_000);
    let exit;
    try {
      exit = await new Promise((done, reject) => {
        child.once("error", reject);
        child.once("close", (code, signal) => done({ code, signal }));
      });
    } finally {
      clearTimeout(timer);
    }
    const path = join(directory, "result.json");
    const result = existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : null;
    const message = checkSmokeResult({ ...exit, timedOut, result, output });
    if (portable) {
      const db = statSync(join(dirname(executable), "data", "stock-income.sqlite"), { throwIfNoEntry: false });
      if (!db?.isFile() || db.size === 0) throw new Error("便携包启动后，EXE 同级的 data/ 中没有 SQLite 账本");
    }
    console.log(`应用启动冒烟通过：${message}`);
  } finally {
    rmSync(directory, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
  }
}

async function main() {
  if (!existsSync(join(desktopDirectory, "out", "renderer", "index.html"))) {
    throw new Error("未找到 out/renderer/index.html，请先执行 npm run build");
  }
  const binary = createRequire(import.meta.url)("electron");
  if (typeof binary !== "string" || !existsSync(binary)) throw new Error("未找到 Electron 可执行文件");
  await runElectronSmoke(binary, desktopDirectory);
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}
