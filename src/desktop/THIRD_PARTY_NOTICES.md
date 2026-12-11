# Third-party notices

本文件记录随 `src/desktop` 构建产物一起分发的第三方组件与许可。产品自身的许可
见仓库根目录 `LICENSE`（当前为私有项目，未授予开源许可）。

> 分发便携 ZIP 时，Electron 运行时会自带 Chromium 的许可文件
> （`LICENSE.electron.txt`、`LICENSES.chromium.html`）。`npm run check:package`
> 会在打包（`--dir`）后校验这两个文件与 asar 入口，2026-12-07 已实际验证通过；
> 若后续修改打包配置，该门禁必须保持通过。

## 运行时与界面依赖

| 组件 | 版本范围 | 许可 | 用途 |
| --- | --- | --- | --- |
| Electron | ^35 | MIT | 桌面外壳（含 Chromium / Node.js） |
| React / React DOM | ^18 | MIT | 渲染层 |
| react-router-dom | ^6 | MIT | 页面路由（HashRouter） |
| @tanstack/react-query | ^5 | MIT | 数据请求与缓存 |
| antd / @ant-design/icons | ^5 | MIT | 组件库与图标 |
| echarts | ^5 | Apache-2.0 | 图表 |
| echarts-for-react | ^3 | MIT | 图表 React 封装 |
| dayjs | ^1 | MIT | 日期处理 |
| exceljs | ^4 | MIT | XLSX 导出 |
| @streamparser/json | 0.0.26 | MIT | 流式读取 JSON 备份 |
| better-sqlite3 | ^13 | MIT | SQLite 绑定 |

## 构建与测试依赖（不进入运行时）

| 组件 | 许可 |
| --- | --- |
| electron-vite / vite / @vitejs/plugin-react | MIT |
| typescript | Apache-2.0 |
| tailwindcss / postcss / autoprefixer | MIT |
| vitest | MIT |
| eslint / @eslint/js / typescript-eslint / eslint-plugin-react-hooks | MIT |
| prettier | MIT |
| electron-builder | MIT |

各依赖的完整许可证文本位于 `node_modules/<package>/LICENSE*`；发布前如需离线归档，
可将对应文件复制到发布目录。

## 新浪 KLC 解码器

`electron/data/sinaKlcDecoder.ts` contains a TypeScript/Node.js adaptation of
the Sina KLC decoder published by AKShare-TS.

Source: <https://github.com/SatoriQuant/AKShare-TS/blob/6feb28ffe6bd9a320ecf0c8cac5edca4f2e137dc/src/utils/jsDecode.ts>

MIT License

Copyright (c) 2026 damage

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## 数据来源

行情、公司行动、停复牌与公告数据来自腾讯、新浪、东方财富、同花顺、百度、巨潮资讯
及沪深京交易所公开接口。数据版权归各上游所有；本产品只在用户本机做研究计算与展示，
不对外再分发数据。上游接口没有面向本产品的稳定契约或 SLA，使用前请自行确认其条款。
