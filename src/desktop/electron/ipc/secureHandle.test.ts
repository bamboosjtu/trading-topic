import { describe, expect, it, vi } from "vitest";
import { AppError } from "../../shared/apiError";
import { IPC_CHANNELS, type IpcChannel } from "../../shared/ipcChannels";
import { createSecureHandle, type IpcMainLike } from "./secureHandle";

interface FakeEvent {
  trusted: boolean;
}

function fakeIpcMain() {
  const listeners = new Map<string, (event: FakeEvent, ...args: unknown[]) => unknown>();
  const ipcMain: IpcMainLike<FakeEvent> = {
    handle(channel, listener) {
      if (listeners.has(channel)) {
        throw new Error(`重复注册通道 ${channel}`);
      }
      listeners.set(channel, listener);
    },
  };
  return {
    ipcMain,
    invoke: (channel: IpcChannel, event: FakeEvent, ...args: unknown[]) => {
      const listener = listeners.get(channel);
      if (!listener) throw new Error(`未注册通道 ${channel}`);
      return listener(event, ...args);
    },
  };
}

function secureHandleWith() {
  const { ipcMain, invoke } = fakeIpcMain();
  const assertSender = vi.fn((event: FakeEvent) => {
    if (!event.trusted) throw new Error("拒绝不可信页面调用");
  });
  const secureHandle = createSecureHandle({ ipcMain, assertSender });
  return { secureHandle, invoke, assertSender };
}

describe("createSecureHandle", () => {
  it("成功结果包成 { ok: true, value } 信封", async () => {
    const { secureHandle, invoke, assertSender } = secureHandleWith();
    secureHandle(IPC_CHANNELS.appHealth, () => ({ status: "ok" }));
    const result = await invoke(IPC_CHANNELS.appHealth, { trusted: true });
    expect(result).toEqual({ ok: true, value: { status: "ok" } });
    expect(assertSender).toHaveBeenCalledOnce();
  });

  it("AppError 的错误码被原样透传", async () => {
    const { secureHandle, invoke } = secureHandleWith();
    secureHandle(IPC_CHANNELS.backtestDetail, () => {
      throw new AppError("NOT_FOUND", "找不到回测结果");
    });
    const result = await invoke(IPC_CHANNELS.backtestDetail, { trusted: true }, "id");
    expect(result).toEqual({
      ok: false,
      error: { code: "NOT_FOUND", message: "找不到回测结果" },
    });
  });

  it("普通异常退化为 INTERNAL，不把异常抛给渲染进程", async () => {
    const { secureHandle, invoke } = secureHandleWith();
    secureHandle(IPC_CHANNELS.stocks, () => {
      throw new Error("数据库忙");
    });
    const result = await invoke(IPC_CHANNELS.stocks, { trusted: true });
    expect(result).toEqual({
      ok: false,
      error: { code: "INTERNAL", message: "数据库忙" },
    });
  });

  it("来源校验失败时拒绝调用且不执行 handler", async () => {
    const { secureHandle, invoke } = secureHandleWith();
    const handler = vi.fn(() => 1);
    secureHandle(IPC_CHANNELS.etfs, handler);
    await expect(
      invoke(IPC_CHANNELS.etfs, { trusted: false }),
    ).rejects.toThrow("拒绝不可信页面调用");
    expect(handler).not.toHaveBeenCalled();
  });

  it("异步 handler 的拒绝同样转为信封", async () => {
    const { secureHandle, invoke } = secureHandleWith();
    secureHandle(IPC_CHANNELS.dataSources, async () => {
      throw new AppError("UPSTREAM", "上游 403");
    });
    const result = await invoke(IPC_CHANNELS.dataSources, { trusted: true });
    expect(result).toEqual({
      ok: false,
      error: { code: "UPSTREAM", message: "上游 403" },
    });
  });
});
