import { describe, expect, it } from "vitest";
import { checkSmokeResult, smokeLaunchOptions } from "./run-app-smoke.mjs";

describe("桌面启动冒烟", () => {
  const success = { code: 0, signal: null, timedOut: false, result: { ok: true, message: "schema=1" }, output: "" };
  it("启动解压后的 EXE 时保留原有临时目录，使用与双击相同的参数", () => {
    const original = { TEMP: "inaccessible-temp", TMP: "separate-tmp", ELECTRON_RUN_AS_NODE: "1" };
    const { env, args } = smokeLaunchOptions("smoke-results", true, original);
    expect(args).toEqual([]);
    expect(env.TEMP).toBe(original.TEMP);
    expect(env.TMP).toBe(original.TMP);
    expect(env).not.toHaveProperty("ELECTRON_RUN_AS_NODE");
    expect(smokeLaunchOptions("smoke-results", true, {}).env).not.toHaveProperty("TEMP");
  });
  it("无控制台输出时也能读取成功结果，但必须同时正常退出", () => {
    expect(checkSmokeResult(success)).toBe("schema=1");
    expect(() => checkSmokeResult({ ...success, code: 2147483651 })).toThrow("0x80000003");
    expect(() => checkSmokeResult({ ...success, code: 1 })).toThrow("主进程报告检查通过，但进程退出异常");
    expect(() => checkSmokeResult({ ...success, result: null })).toThrow("未收到");
    expect(() => checkSmokeResult({ ...success, result: { ok: true } })).toThrow("缺少消息");
  });
  it("保留应用错误、超时和原生退出码", () => {
    expect(() => checkSmokeResult({ ...success, result: { ok: false, message: "SQLite 打开失败" } })).toThrow("SQLite 打开失败");
    expect(() => checkSmokeResult({ ...success, timedOut: true })).toThrow("超时");
    expect(() => checkSmokeResult({ ...success, code: 2147483651, result: null })).toThrow("0x80000003");
  });
});
