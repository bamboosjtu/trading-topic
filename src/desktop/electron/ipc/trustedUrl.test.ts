import { describe, expect, it } from "vitest";
import { pathToFileURL } from "node:url";
import { isTrustedAppUrl } from "./trustedUrl";

const rendererIndexPath = "C:\\app\\resources\\app.asar\\renderer\\index.html";
const rendererUrl = pathToFileURL(rendererIndexPath).href;

describe("isTrustedAppUrl（打包模式）", () => {
  it("只允许精确等于 renderer/index.html 的 file 页面", () => {
    expect(isTrustedAppUrl(rendererUrl, { rendererIndexPath })).toBe(true);
    expect(isTrustedAppUrl(`${rendererUrl}#/trades`, { rendererIndexPath })).toBe(
      true,
    );
  });

  it("拒绝其他本地文件、远程页面与非法 URL", () => {
    const otherFile = pathToFileURL("C:\\app\\resources\\app.asar\\other.html").href;
    expect(isTrustedAppUrl(otherFile, { rendererIndexPath })).toBe(false);
    expect(isTrustedAppUrl("https://example.com/", { rendererIndexPath })).toBe(
      false,
    );
    expect(isTrustedAppUrl("javascript:alert(1)", { rendererIndexPath })).toBe(
      false,
    );
    expect(isTrustedAppUrl("not a url", { rendererIndexPath })).toBe(false);
  });
});

describe("isTrustedAppUrl（开发模式）", () => {
  const devUrl = "http://127.0.0.1:5173/";

  it("允许同源且路径前缀匹配的页面", () => {
    expect(isTrustedAppUrl(`${devUrl}#/backtest`, { devUrl, rendererIndexPath })).toBe(
      true,
    );
    expect(isTrustedAppUrl(`${devUrl}assets/index.js`, { devUrl, rendererIndexPath })).toBe(
      true,
    );
  });

  it("拒绝异源、不同端口与路径逃逸", () => {
    expect(
      isTrustedAppUrl("https://127.0.0.1:5173/", { devUrl, rendererIndexPath }),
    ).toBe(false);
    expect(
      isTrustedAppUrl("http://127.0.0.1:5174/", { devUrl, rendererIndexPath }),
    ).toBe(false);
    expect(
      isTrustedAppUrl("http://127.0.0.1:5173.evil.com/", {
        devUrl,
        rendererIndexPath,
      }),
    ).toBe(false);
  });
});
