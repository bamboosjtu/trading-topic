import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * CSS 颜色漂移守卫。
 *
 * `index.css` 的 `:root` 承载跨组件语义 token；其余位置仍有一批已登记为
 * "页面级装饰色"的十六进制值。本脚本统计 `:root` 之外的颜色数量，与基线比较：
 * 新增（或改多）就失败，要求复用已有 token 或显式更新基线（`--update`）。
 *
 * 基线只是制止继续漂移，不代表这些颜色是理想状态；收敛计划见 DESIGN_SYSTEM。
 */
const desktopDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const cssPath = join(desktopDirectory, "renderer", "src", "index.css");
const baselinePath = join(desktopDirectory, "scripts", "css-color-baseline.json");

/** 去掉 :root 声明块，只统计业务样式中的颜色。 */
function stripRootBlock(css) {
  const lines = css.split("\n");
  let inRoot = false;
  const kept = [];
  for (const line of lines) {
    if (!inRoot && line.trim().startsWith(":root")) {
      inRoot = true;
      continue;
    }
    if (inRoot) {
      if (line.trim() === "}") inRoot = false;
      continue;
    }
    kept.push(line);
  }
  return kept.join("\n");
}

const css = readFileSync(cssPath, "utf8");
const outsideRoot = stripRootBlock(css);
const colors = (outsideRoot.match(/#[0-9a-fA-F]{3,8}/g) ?? []).map((color) =>
  color.toLowerCase(),
);
const unique = new Set(colors);

const current = { occurrences: colors.length, unique: unique.size };
const update = process.argv.includes("--update");
const baseline = update
  ? current
  : JSON.parse(readFileSync(baselinePath, "utf8"));

if (current.occurrences > baseline.occurrences || current.unique > baseline.unique) {
  console.error(
    `CSS 颜色漂移：当前 ${current.occurrences} 处 / ${current.unique} 种，` +
      `基线 ${baseline.occurrences} 处 / ${baseline.unique} 种。`,
  );
  console.error("请复用 index.css 的 --color-* token，或运行 npm run check:css-colors -- --update 更新基线。");
  process.exit(1);
}

if (update) {
  writeFileSync(baselinePath, `${JSON.stringify(current, null, 2)}\n`, "utf8");
  console.log(`已更新颜色基线：${current.occurrences} 处 / ${current.unique} 种`);
} else {
  console.log(
    `CSS 颜色门禁通过：${current.occurrences} 处 / ${current.unique} 种（基线 ${baseline.occurrences}/${baseline.unique}）`,
  );
}
