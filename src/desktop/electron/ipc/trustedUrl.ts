import { pathToFileURL } from "node:url";

export interface TrustedUrlOptions {
  /** 开发模式的 renderer URL（ELECTRON_RENDERER_URL）；打包模式为空。 */
  devUrl?: string;
  /** 打包后 renderer/index.html 的绝对路径。 */
  rendererIndexPath: string;
}

/**
 * 判断 URL 是否为可信的应用页面。
 *
 * - 开发模式：严格校验 origin 与 pathname 前缀，不用 `startsWith` 直接比较整串；
 * - 打包模式：只允许 `file:` 协议下精确等于 renderer/index.html 的页面。
 *
 * 渲染进程会拿到 `window.desktop`，任何窗口内导航到外部页面都必须先被这里拒绝。
 */
export function isTrustedAppUrl(
  url: string,
  options: TrustedUrlOptions,
): boolean {
  try {
    const target = new URL(url);
    if (options.devUrl) {
      const trusted = new URL(options.devUrl);
      return (
        target.origin === trusted.origin &&
        target.pathname.startsWith(trusted.pathname)
      );
    }
    const trustedFile = pathToFileURL(options.rendererIndexPath);
    return (
      target.protocol === "file:" &&
      target.pathname === trustedFile.pathname
    );
  } catch {
    return false;
  }
}
