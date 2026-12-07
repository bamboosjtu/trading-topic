import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { IPC_CHANNELS } from "../../shared/ipcChannels";

function source(relativePath: string): string {
  return readFileSync(
    fileURLToPath(new URL(relativePath, import.meta.url)),
    "utf8",
  );
}

/**
 * 通道覆盖的静态契约：
 * - main 里注册的通道必须与 IPC_CHANNELS 完全一致（漏注册会在运行时
 *   变成 "No handler registered"）；
 * - 两侧都不允许再出现裸字符串通道名；
 * - main 不允许绕过 secureHandle 直接注册 ipcMain.handle。
 */
describe("IPC 通道覆盖", () => {
  it("main 注册的通道与注册表完全一致且无重复", () => {
    const main = source("../main.ts");
    const names = [...main.matchAll(/secureHandle\(\s*IPC_CHANNELS\.(\w+)/g)].map(
      (match) => match[1],
    );
    expect(names.length).toBeGreaterThan(0);
    expect(new Set(names).size).toBe(names.length);
    const registered = names
      .map((name) => IPC_CHANNELS[name as keyof typeof IPC_CHANNELS])
      .sort();
    const expected = [...Object.values(IPC_CHANNELS)].sort();
    expect(registered).toEqual(expected);
  });

  it("main 和 preload 都不再使用裸字符串通道", () => {
    for (const relativePath of ["../main.ts", "../preload.ts"]) {
      const text = source(relativePath);
      const literals = (text.match(/"[\w-]+:[\w:-]+"/g) ?? []).filter(
        // 排除 node:fs 这类内置模块名，只关心 IPC 通道形态。
        (literal) => !literal.startsWith('"node:'),
      );
      expect(literals).toEqual([]);
    }
  });

  it("main 不绕过 secureHandle 直接注册 handler", () => {
    expect(source("../main.ts")).not.toContain("ipcMain.handle(");
  });
});
