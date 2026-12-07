import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  checkDomainBoundaries,
  scanDir,
  scanFile,
} from "../scripts/check-domain-boundaries.mjs";

const cleanup = [];

// 用例需要构造"违规内容"，但本文件同样在 scripts/ 扫描范围内，因此违规路径
// 必须由片段拼出，避免门禁把测试夹具本身当成真实引用（门禁不做白名单豁免）。
const CROSS_DOMAIN_PREFIX = ["..", "..", String.fromCharCode(47) + "lab" + "s"].join("/");
const RESEARCH_PREFIX = ["..", "..", String.fromCharCode(47) + "resear" + "ch"].join("/");

function tempProject() {
  const root = mkdtempSync(join(tmpdir(), "domain-boundary-"));
  cleanup.push(root);
  const electron = join(root, "electron");
  mkdirSync(electron, { recursive: true });
  return { root, electron };
}

afterEach(() => {
  while (cleanup.length) rmSync(cleanup.pop(), { recursive: true, force: true });
});

describe("域隔离门禁", () => {
  it("真实仓库扫描到文件且没有违规引用", () => {
    const { scannedFiles, violations } = checkDomainBoundaries();
    const total = scannedFiles.reduce((sum, item) => sum + item.files, 0);
    // 门禁曾在 Windows 上静默扫描 0 个文件却仍然"通过"，这条断言防止复发。
    expect(total).toBeGreaterThan(80);
    expect(violations).toEqual([]);
  });

  it("发现跨域 import 时报告违规", () => {
    const { electron } = tempProject();
    const target = join(electron, "leak.ts");
    writeFileSync(target, `import x from "${CROSS_DOMAIN_PREFIX}/x";\n`);
    const violations = scanFile(target, { forbidChildProcess: true });
    expect(violations.length).toBeGreaterThan(0);
    expect(violations.map((violation) => violation.label)).toContain("跨域 import/require");
  });

  it("发现跨域文件路径字符串时报告违规", () => {
    const { electron } = tempProject();
    const target = join(electron, "leak2.ts");
    writeFileSync(target, `const dir = "${RESEARCH_PREFIX}/topic/data";\n`);
    expect(scanFile(target, { forbidChildProcess: false })).toHaveLength(1);
  });

  it("产品进程内的 child_process 违规，脚本目录不禁止", () => {
    const { root, electron } = tempProject();
    const productFile = join(electron, "spawn.ts");
    writeFileSync(productFile, 'import { spawn } from "child_process";\n');
    expect(scanFile(productFile, { forbidChildProcess: true })).toHaveLength(1);
    expect(scanFile(productFile, { forbidChildProcess: false })).toHaveLength(0);

    const scripts = join(root, "scripts");
    mkdirSync(scripts, { recursive: true });
    const scriptFile = join(scripts, "allowed.mjs");
    writeFileSync(scriptFile, 'import { spawn } from "node:child_process";\n');
    // 允许形态：node:child_process 不在禁止列表内（禁止的是裸 child_process）。
    expect(scanFile(scriptFile, { forbidChildProcess: false })).toHaveLength(0);
  });

  it("不存在或空目录返回零文件而不是静默通过", () => {
    const state = scanDir(join(tmpdir(), "definitely-missing-dir"), {
      forbidChildProcess: true,
    });
    expect(state.scannedFiles).toBe(0);
    expect(state.violations).toEqual([]);
  });

  it("忽略 node_modules 与 out 等生成目录", () => {
    const { root, electron } = tempProject();
    const nodeModules = join(electron, "node_modules", "pkg");
    mkdirSync(nodeModules, { recursive: true });
    writeFileSync(join(nodeModules, "index.js"), `const x = "${CROSS_DOMAIN_PREFIX}/x";\n`);
    const out = join(electron, "out");
    mkdirSync(out, { recursive: true });
    writeFileSync(join(out, "bundle.js"), `require("${RESEARCH_PREFIX}/x");\n`);
    const state = scanDir(electron, { forbidChildProcess: true });
    expect(state.scannedFiles).toBe(0);
    expect(state.violations).toEqual([]);
    expect(root).toBeTruthy();
  });
});
