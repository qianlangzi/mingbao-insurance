# 明保｜AI 保险顾问与投保平台

明保把条款咨询、保障方案比较和车险投保接入同一工作台。客户可以查原文、选方案，并把已确认的险种、保额和起保日期带入申请。业务员在补件和异常环节接手，审计员按申请编号追溯关键操作。

## 从干净检出启动

需要 Python 3.11+ 和 Docker Compose v2.24.4+。执行下列命令启动前端、API、PostgreSQL、Milvus 和 MinIO，执行 Alembic 迁移并导入随仓库提供的合成车险知识。

```bash
python scripts/portfolio.py up
python scripts/portfolio.py credentials
python scripts/portfolio.py evaluate
```

工作台默认监听本机 `127.0.0.1:8080`。用 `credentials` 输出的客户、业务员或审计员令牌登录。快速启动采用 `native` 业务适配器、本地确定性向量和原文摘录。费率计算、核保规则、申请状态转换、幂等和审计均由应用执行。外部模型、保司和支付通道通过配置接入。

```bash
python scripts/portfolio.py down
```

停止后保留隔离环境的数据卷。首次启动需要下载镜像和构建依赖。环境配置、知识导入及发布步骤见[部署与发布](docs/mingbao-release.md)。

## 面试验证路径

1. 用客户账号登录，打开「保险顾问」。查询车险术语，展开引用原文，选择随申请留档。
2. 比较两种保障组合，填写意向保司和起保日期。确认后进入原车险工作台。重复提交同一选择会返回同一个申请。
3. 核对车辆和投保资料，进入报价、核保和收款核验。遇到资料冲突或需补件时转交归属业务员，处理后恢复原申请。
4. 通过「办理记录」取得申请编号，换审计员账号查询并导出时间线。事件记录包含请求编号、操作者、状态版本及可核验的业务依据。

`native` 模式以版本化费率表、规则核保和业务员收款登记生成投保确认书。作品集环境适用合成资料和测试凭证。线上收款对账和正式保单由已接入的业务网关承接。正式业务还需使用经审核的条款、费率、身份服务和已验收的保司/支付接口。

## 架构与关键实现

```mermaid
flowchart LR
    UI["React 工作台"] -->|"HTTP / SSE"| API["FastAPI"]
    API --> Graph["LangGraph 条件路由"]
    Graph --> Tools["LangChain 条款检索与方案比较工具"]
    Tools --> RAG["父子块检索 · BM25 · RRF · Rerank"]
    RAG --> Milvus[("Milvus 向量子块")]
    RAG --> PG[("PostgreSQL 父块 · 申请 · 审计")]
    API --> Workflow["车险状态机 · 核保 · 人工接管"]
    Workflow --> PG
    Workflow --> MinIO[("MinIO 私有材料")]
    Workflow --> Provider["本地规则或外部业务网关"]
```

| 项目能力 | 实现位置 |
| --- | --- |
| 顾问和办理编排 | [LangGraph 路由和 LangChain 工具](agent-service/app/agents/)，[咨询到投保的结构化交接](agent-service/app/services/advisor.py) |
| 知识溯源与拒答 | [版本化入库、父子块检索与生成](agent-service/app/rag/)，引用保留文档、章节或行号与索引版本 |
| 业务一致性 | [车险状态机](agent-service/app/services/workflow.py)，[PostgreSQL 操作租约](agent-service/app/repositories/leases.py)，事务外调用供应商，短事务校验版本并回写 |
| 权限与审计 | [账号与会话](agent-service/app/repositories/auth.py)，[审计查询](agent-service/app/api/audit.py)，[追加写入迁移](agent-service/migrations/versions/0002_advisor_audit.py) |

技术栈为 Python、FastAPI、SQLAlchemy、LangChain、LangGraph、PostgreSQL、Milvus、MinIO、SSE、React、Docker。顾问端复用了课程项目的路由思路和引用展示方式，车险申请、核保补件、人工接管、收款核验和审计沿用业务状态机。

## 如何复测

- **离线回归**通过 `python scripts/portfolio.py evaluate` 运行固定合成样本。它验证真实存储和检索链路上的命中、拒答及引用，产出 JSON 报告。
- **外部模型评测**使用 `agent-service` 中的 `uv run python -m scripts.evaluate_rag --profile live`。使用对应语料、题集、embedding 与重排配置，以独立报告记录。历史业务语料 307 条父记录、334 个向量子块。原有 12 道题的结果为固定回归集记录，出处和范围见[验证记录](docs/validation.md)。
- **工程回归**由 [GitHub Actions](.github/workflows/ci.yml) 执行后端测试、前端构建及隔离启动检查。运行命令及环境设置见[工程审查与验证](docs/portfolio-review.md)。

[产品需求](docs/PRD-mingbao.md) · [架构说明](docs/architecture.md) · [业务网关契约](docs/integrations.md)
