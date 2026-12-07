/**
 * IPC 错误契约。
 *
 * 主进程不再把异常直接抛给渲染进程：每个 handler 返回信封，
 * 由 renderer/src/api/client.ts 解包成带 `code` 的 ApiError。
 * UI 因此可以区分"不存在"与"暂时失败"，而不是把所有错误都当成数据损坏。
 */
export type ApiErrorCode =
  | "VALIDATION"
  | "NOT_FOUND"
  | "CONFLICT"
  | "DATA_QUALITY"
  | "UPSTREAM"
  | "INTERNAL";

export interface ApiErrorPayload {
  code: ApiErrorCode;
  message: string;
}

export type ApiEnvelope<T> =
  | { ok: true; value: T }
  | { ok: false; error: ApiErrorPayload };

/** 业务错误：保留原始中文 message，同时携带可判别的错误码。 */
export class AppError extends Error {
  readonly code: ApiErrorCode;

  constructor(code: ApiErrorCode, message: string) {
    super(message);
    this.name = "AppError";
    this.code = code;
  }
}

export function isAppError(error: unknown): error is AppError {
  return error instanceof AppError;
}

/** 把任意异常收敛为可跨 IPC 传输的错误载荷。 */
export function toApiErrorPayload(error: unknown): ApiErrorPayload {
  if (isAppError(error)) {
    return { code: error.code, message: error.message };
  }
  const message = error instanceof Error ? error.message : String(error);
  return { code: "INTERNAL", message };
}

/** 主进程 handler 统一返回成功信封。 */
export function apiSuccess<T>(value: T): ApiEnvelope<T> {
  return { ok: true, value };
}

/** 主进程 handler 统一返回失败信封（不抛出到 Electron 的 invoke 层）。 */
export function apiFailure(error: unknown): ApiEnvelope<never> {
  return { ok: false, error: toApiErrorPayload(error) };
}
