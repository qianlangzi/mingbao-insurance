# 基础设施审计状态

2026-11-15：本轮已完成后端拆分、PostgreSQL 与 MinIO 迁移、Milvus 语义检索；随后把 LLM、embedding 与 reranker 全部切换为第三方 OpenAI 兼容 HTTP 服务，移除 Ollama、ONNX 运行时与本地模型缓存。

当前事实与实现边界见 [运行架构](architecture.md)，启动、迁移和恢复见 [运维说明](operations.md)。

[2026-11-14 初版审计](architecture-audit-v1.md) 保留为历史记录，描述的是改造前状态。业务能力已分为 `native`（本地识别+计费+核保+确认书）、`http`（外部网关）与 `demo`（显式开关）三种适配器。`native` 消除了样例数据：保费来自版本化费率表，核保来自规则引擎，收款为线下凭证登记。真实保司保单与在线支付仍需供应商契约与资质。
