import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { profileDirectory } from "./profileDirectory";

describe("桌面数据目录", () => {
  const cwd = process.cwd();
  const portableDirectory = join(cwd, "任意可写目录");
  it("便携包随 EXE 保存数据，移动后继续使用同级 data", () => {
    for (const folder of [portableDirectory, join(cwd, "另一个目录")]) {
      const executable = join(folder, "investment_research.exe");
      expect(profileDirectory({ packaged: true, executable, cwd }))
        .toBe(join(folder, "data"));
    }
  });
  it("解压后的冒烟和双击使用同一个账本路径，独立于结果目录和当前工作目录", () => {
    const smokeDirectory = join(portableDirectory, "smoke");
    const executable = join(portableDirectory, "investment_research.exe");
    expect(profileDirectory({ packaged: true, executable, smokeDirectory, cwd }))
      .toBe(join(portableDirectory, "data"));
  });
  it("开发模式沿用工作区，单独冒烟隔离开发账本", () => {
    const executable = join(cwd, "node_modules", "electron", "dist", "electron.exe");
    const smokeDirectory = join(cwd, "smoke");
    expect(profileDirectory({ packaged: false, executable, cwd })).toBe(join(cwd, ".userData"));
    expect(profileDirectory({ packaged: false, executable, smokeDirectory, cwd })).toBe(join(smokeDirectory, "profile"));
  });
});
