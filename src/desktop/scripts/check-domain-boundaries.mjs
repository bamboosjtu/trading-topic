/**
 * 域隔离自动门禁。
 *
 * 禁止 src/desktop 产品代码中出现指向 labs/ 或 research/ 的引用：
 * - import/require 路径
 * - fs 路径字符串
 * - 产品进程内的 child_process 调用（防止把研究代码当外部命令执行）
 *
 * 放入 pretest 和 prebuild，防止架构回退。
 *
 * 注意两个曾经踩过的坑，修改本文件时不要退回去：
 * 1. 不能使用 `new URL("..", import.meta.url).pathname` 计算根目录：Windows 下
 *    它返回 `/C:/...`，`path.join` 拼出的路径不存在，扫描会静默返回 0 个文件
 *    并且仍然"通过"。必须使用 `fileURLToPath`。
 * 2. 扫描结果必须校验文件数，任何一次空扫描都视为失败，避免门禁再次空转。
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { join, relative } from "node:path";

export const PRODUCT_ROOT = fileURLToPath(new URL("..", import.meta.url));

/** 需要扫描的产品目录。scripts 只检查跨域引用，不禁止 child_process。 */
export const SCAN_TARGETS = Object.freeze([
  { dir: join(PRODUCT_ROOT, "electron"), forbidChildProcess: true },
  { dir: join(PRODUCT_ROOT, "renderer"), forbidChildProcess: true },
  { dir: join(PRODUCT_ROOT, "shared"), forbidChildProcess: true },
  { dir: join(PRODUCT_ROOT, "scripts"), forbidChildProcess: false },
]);

/** 与产品无关的目录，避免把构建产物或本地数据当成源码。 */
const SKIPPED_DIRECTORIES = new Set(["node_modules", ".userData", "out", "release"]);

const SCAN_EXTENSIONS = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"]);

/** 本文件自身包含禁止模式的正则文本，必须跳过。 */
const SELF_PATH = fileURLToPath(import.meta.url);

export const BASE_FORBIDDEN_PATTERNS = Object.freeze([
  {
    label: "跨域 import/require",
    // 同时覆盖 `import x from "…"`、`import "…"`、`import("…")` 与 `require("…")`。
    pattern: /(?:from|import|require)\s*\(?\s*['"][^'"]*(?:\/labs\/|\/research\/)/,
  },
  {
    label: "跨域文件路径字符串",
    pattern: /['"][^'"]*(?:\/labs\/|\/research\/)[^'"]*['"]/,
  },
]);

export const CHILD_PROCESS_PATTERN = Object.freeze({
  label: "产品进程内 child_process",
  // 覆盖 require("child_process")、import ... from "child_process" 与动态 import。
  pattern: /(?:require\s*\(\s*|from\s+|import\s*\(\s*|\bimport\s+)['"]child_process['"]/,
});

function isScannableSource(filePath) {
  const dot = filePath.lastIndexOf(".");
  return dot >= 0 && SCAN_EXTENSIONS.has(filePath.slice(dot));
}

function exists(dirPath) {
  try {
    return statSync(dirPath).isDirectory();
  } catch {
    return false;
  }
}

/**
 * 扫描单个文件，返回违规列表。导出以便单测覆盖"能发现违规"的正向路径。
 */
export function scanFile(filePath, { forbidChildProcess }) {
  const content = readFileSync(filePath, "utf8");
  const patterns = forbidChildProcess
    ? [...BASE_FORBIDDEN_PATTERNS, CHILD_PROCESS_PATTERN]
    : BASE_FORBIDDEN_PATTERNS;
  const violations = [];
  for (const { label, pattern } of patterns) {
    const match = content.match(pattern);
    if (match) violations.push({ file: filePath, label, match: match[0] });
  }
  return violations;
}

/**
 * 递归扫描目录，返回 `{ violations, scannedFiles }`。
 * `scannedFiles` 用于断言门禁确实扫到了东西。
 */
export function scanDir(dir, options, state = { scannedFiles: 0, violations: [] }) {
  if (!exists(dir)) return state;
  for (const entry of readdirSync(dir)) {
    if (SKIPPED_DIRECTORIES.has(entry)) continue;
    const fullPath = join(dir, entry);
    const stat = statSync(fullPath);
    if (stat.isDirectory()) {
      scanDir(fullPath, options, state);
      continue;
    }
    if (!isScannableSource(fullPath)) continue;
    if (fullPath === SELF_PATH) continue;
    state.scannedFiles += 1;
    state.violations.push(...scanFile(fullPath, options));
  }
  return state;
}

/** 扫描全部产品目录；返回汇总结果，不打印、不退出。 */
export function checkDomainBoundaries() {
  const scannedFiles = [];
  const violations = [];
  for (const target of SCAN_TARGETS) {
    const state = scanDir(target.dir, {
      forbidChildProcess: target.forbidChildProcess,
    });
    scannedFiles.push({ dir: target.dir, files: state.scannedFiles });
    violations.push(...state.violations);
  }
  return { scannedFiles, violations };
}

function main() {
  const { scannedFiles, violations } = checkDomainBoundaries();
  const totalFiles = scannedFiles.reduce((sum, item) => sum + item.files, 0);
  if (totalFiles === 0) {
    console.error("域隔离检查失败：没有扫描到任何源码文件（门禁空转）");
    process.exit(1);
  }
  if (violations.length) {
    console.error("域隔离检查失败：发现跨域引用");
    for (const violation of violations) {
      console.error(
        `  ${relative(PRODUCT_ROOT, violation.file)}: [${violation.label}] ${violation.match}`,
      );
    }
    process.exit(1);
  }
  console.log(
    `域隔离检查通过：扫描 ${totalFiles} 个文件（${scannedFiles
      .map((item) => `${relative(PRODUCT_ROOT, item.dir) || "."}:${item.files}`)
      .join("，")}），未发现指向 labs/ 或 research/ 的引用`,
  );
}

// 仅在被直接执行时运行；被测试 import 时不产生副作用。
if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  main();
}
