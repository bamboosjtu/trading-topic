# 项目文档

本目录保存跨实验或面向产品开发的长期文档。

## 产品文档（`product/`）

- [`product/PRD_R1.md`](product/PRD_R1.md)：攒股收息 R1 需求、金融口径、验收标准和非目标。
- [`product/ARCHITECTURE.md`](product/ARCHITECTURE.md)：进程边界、IPC 错误契约、用例服务、数据来源，
  以及范围 / 非目标 / 验收基线。
- [`product/RUNBOOK.md`](product/RUNBOOK.md)：发布、回滚、数据源故障处置与跨年日历维护。
- [`product/DESIGN_SYSTEM.md`](product/DESIGN_SYSTEM.md)：颜色 token、版式与视觉验收清单。
- [`product/desktop_ui/`](product/desktop_ui/)：每个一级页面的 UI 设计简述与配套截图。
- [`product/adr/`](product/adr/README.md)：架构决策记录（ADR），按时间线保留取舍与后果。

## 产品工程文档（`src/desktop/`）

- [`README.md`](../src/desktop/README.md)：开发命令与能力边界；
- [`docs/数据源.md`](../src/desktop/docs/数据源.md)：端点、主备关系、严格门禁与剩余风险；
- [`tests/README.md`](../src/desktop/tests/README.md)：测试分层、smoke 证据格式与已知缺口；
- [`reviews/`](../src/desktop/reviews/README.md)：按期归档的评审结论与未关闭风险；
- [`THIRD_PARTY_NOTICES.md`](../src/desktop/THIRD_PARTY_NOTICES.md)：随包第三方组件与许可。

Labs、Research、Src 三域隔离的完整决策见根目录 [`AGENTS.md`](../AGENTS.md) 与
[`product/ARCHITECTURE.md`](product/ARCHITECTURE.md) 第 1 节，不单独维护"三域隔离"ADR。
