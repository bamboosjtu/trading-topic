# ADR-0001 取消 Python sidecar，改为 IPC 单进程架构

- 状态：Accepted
- 日期：2026-07-30

## 背景

早期方案由 Electron 主进程拉起 Python 子进程（复用研究侧的数据获取与计算），
通过本地 HTTP 端口通信。该方案带来：子进程生命周期管理、随机端口与令牌、CORS、
双语言打包（Python 运行时 + 依赖体积）、跨语言口径漂移与难以单测的边界。

## 决策

- 产品只使用 Node.js/TypeScript，不启动 Python、不监听本地 HTTP 端口；
- 领域计算、数据获取、SQLite、备份校验全部在主进程完成；
- 渲染进程通过受限 preload API 与白名单 IPC 通道访问业务能力；
- IPC handler 统一返回 `{ ok, value | error: { code, message } }` 信封，渲染侧解包为
  带错误码的 `ApiError`，避免"错误只有中文字符串"导致 UI 无法区分不存在与暂时失败。

## 后果

正面：

- 打包体积与启动路径单一化，无子进程/端口/令牌管理；
- 领域层是可脱离 Electron 的纯函数，可用 Vitest 直接覆盖；
- 错误码可跨进程稳定传递（自定义 Error 子类过 contextBridge 会丢字段）。

负面/代价：

- 数据适配器必须用 Node.js 重写一遍，与 Research 的 Python 实现有意重复；
- 长任务只能走单次 `invoke`，没有进度事件与取消（当前回测串行取数，UI 只显示加载态）。

后续动作：若未来引入长任务进度或取消，应作为新 ADR 评估，不在现有通道上打补丁。
