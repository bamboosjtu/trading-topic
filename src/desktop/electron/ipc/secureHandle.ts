import { apiFailure, apiSuccess } from "../../shared/apiError";
import type { IpcChannel } from "../../shared/ipcChannels";

/** ipcMain 的最小接口：只用于注册 handler，便于在单测中替换。 */
export interface IpcMainLike<Event> {
  handle(
    channel: string,
    listener: (event: Event, ...args: unknown[]) => unknown,
  ): void;
}

export interface SecureHandleOptions<Event> {
  ipcMain: IpcMainLike<Event>;
  /** 来源校验：不通过时直接抛出，异常会向渲染进程传播而不是包成信封。 */
  assertSender: (event: Event) => void;
}

/**
 * IPC handler 的统一包装：
 * - 先校验调用来源（不可信页面直接拒绝，不进入业务逻辑）；
 * - 业务异常收敛为 `{ ok: false, error }` 信封，成功值包成 `{ ok: true, value }`；
 * - 通道名必须是 `shared/ipcChannels.ts` 中的键，避免两侧裸字符串漂移。
 */
export function createSecureHandle<Event>({
  ipcMain,
  assertSender,
}: SecureHandleOptions<Event>) {
  return function secureHandle<Args extends unknown[], Result>(
    channel: IpcChannel,
    handler: (event: Event, ...args: Args) => Result | Promise<Result>,
  ): void {
    ipcMain.handle(channel, async (event, ...args) => {
      assertSender(event);
      try {
        return apiSuccess(await handler(event, ...(args as Args)));
      } catch (error) {
        return apiFailure(error);
      }
    });
  };
}
