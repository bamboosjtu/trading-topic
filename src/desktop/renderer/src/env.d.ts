/// <reference types="vite/client" />

import type { DesktopBridge } from "../../shared/contracts";

declare global {
  interface Window {
    /** 由 electron/preload.ts 注入；纯浏览器环境下不存在。 */
    desktop?: DesktopBridge;
  }
}

export {};
