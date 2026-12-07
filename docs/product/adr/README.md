# 架构决策记录（ADR）

ADR 记录"为什么这样设计"以及后果，不重复需求与实现细节。每条决策一旦被新的
ADR 取代，保留原文并标注 `Superseded by ADR-XXXX`。

| 编号 | 标题 | 状态 | 日期 |
| --- | --- | --- | --- |
| [0001](0001-ipc-only-no-sidecar.md) | 取消 Python sidecar，改为 IPC 单进程架构 | Accepted | 2026-07-30 |
| [0002](0002-schema-1-no-migration.md) | 唯一 Schema 1 与固定指纹，不提供迁移 | Accepted | 2026-07-31 |
| [0003](0003-data-integrity-over-availability.md) | 数据完整性优先于可用性 | Accepted | 2026-08-09 |

## 模板

```markdown
# ADR-XXXX 标题

- 状态：Proposed / Accepted / Superseded by ADR-YYYY
- 日期：YYYY-MM-DD

## 背景
## 决策
## 后果（正面 / 负面 / 需要的后续动作）
```
