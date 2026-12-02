# 明保集成与发布

明保沿用车险仓库的 FastAPI 服务、React 工作台、PostgreSQL 状态机、Milvus 检索和 MinIO 私有材料存储。保险顾问入口复用了课程项目的 SSE 响应方式和条款引用模式。顾问的 LangGraph 根据明确意图调用知识检索或车险方案比较。现有车险流程继续负责资料确认、续保、报价、核保、补件、收款核验和人工接管。

## 预发布启动

面试和本机验收直接使用 `python scripts/portfolio.py up`，运行方式见 [README](../README.md)。下列步骤用于已配置外部模型或业务网关的环境。

1. 运行 `python scripts/bootstrap.py` 生成本地基础设施配置。按 `agent-service/.env.example` 配置 `agent-service/.env`，或用 `MINGBAO_ENV_FILE` 指定测试配置文件。
2. 用合成资料试用时设置 `PROVIDER_MODE=demo`、`DEMO_ALLOWED=true` 和 `RAG_GENERATION=extractive`。演示环境与正式环境使用独立数据、索引和账号。
3. 在仓库根目录依次执行下面命令。MinIO 镜像从固定的上游源码版本构建。迁移服务先执行 Alembic，API 检查数据库版本后就绪，Nginx 在本机端口提供工作台。[MinIO 社区版分发方式](https://github.com/minio/minio#source-only-distribution)

```powershell
docker compose --env-file deploy/.env -f deploy/compose.yml -f deploy/compose.app.yml build api web minio
docker compose --env-file deploy/.env -f deploy/compose.yml -f deploy/compose.app.yml up -d --wait
Invoke-WebRequest http://127.0.0.1:8080/health/ready
```

默认访问地址为 `http://127.0.0.1:8080`。已有同名 Compose 项目时，这条命令复用其基础设施。发布时指定独立的 Compose 项目和端口配置。生产部署需由入口网关提供 HTTPS，应用连接采用 `MINGBAO_DATABASE_URL` 配置受限数据库账号，迁移连接另设 `MINGBAO_MIGRATION_DATABASE_URL`。运行账号只对 `audit_events` 有 `SELECT` 和 `INSERT` 权限。将业务和存储凭证交给目标环境的密钥系统。

## 功能验证

1. 客户登录后进入「保险顾问」，查条款并选择是否携带依据，比较车险方案后填写意向保司和起保日期，确认创建申请。
2. 原咨询重复确认应返回原申请。刷新后重新进入顾问，可以从最近比较记录打开原申请。申请内保留险种、保额、起保日期和选中的条款引用。
3. 继续补齐车辆和身份资料。需要人工处理时由归属业务员接管，处理后按原状态恢复。
4. 使用配置为 `auditor` 的审核账号登录，输入申请号查看和导出审计记录。在演示环境通过「使用访问令牌登录」进入。客户和业务员无访问权限。审计记录包含请求编号、操作者、状态版本和部分报价或收款流水标识。记录不包含证件影像、完整证件号码和自由文本。

顾问接口为 `POST /api/v1/advisor/consultations`。传入 `stream=true` 时响应为 SSE。比较记录和申请由 PostgreSQL 同事务关联，覆盖并发重试。审计接口为 `GET /api/v1/audit/cases/{case_id}/events`，接受 `limit`、`offset` 和 `export`。

## 知识审核

正式顾问检索只使用已审核的知识条目。业务审核人应确认文件内容及来源，并记录文件 SHA-256 和账号标识。数据管理员以只读方式挂载该文件后执行导入。已审核文件独立生成索引版本，索引成功后才切换为新版本。

```powershell
uv run python -m scripts.index_knowledge --source <已审核文件> --reviewed-sha256 <审核记录摘要> --reviewer <审核账号>
uv run python -m scripts.evaluate_rag --profile live
```

导入执行目录为 `agent-service`。知识材料可使用工作簿、CSV、Markdown 或文本。提供 PDF 条款时，先整理为带原章节或页码定位的可导入文本。当前比较页提供两个车险搭配模板，客户在办理阶段取得报价。

## 正式业务发布

发布记录关联 Git 提交、镜像摘要、数据库版本、知识版本、回归结果和业务批准。预发布使用合成证件和测试凭证。确认正式身份接入、保司授权的产品条款和费率、保司续保及核保接口、支付回查与对账，以及保单签发通道后，再开放真实交易。当前收款网关采用服务端主动查询，供应商回调及验签按签订的网关协议验收。

预发布配置 `AUTH_TOKENS` 时为每个用户设置独立、稳定的 `id`，通过 `salesperson_id` 绑定归属。审计令牌使用独立账号。迁移历史账号时沿用原 `owner_id` 或先执行经验证的归属迁移。

更新前备份 PostgreSQL 和 MinIO，记录 Milvus 索引版本并保留可重建的经过审核的源文件。回退应用时核对旧镜像对现有 schema 的兼容性。迁移 0002 包含咨询和审计数据，执行降级前须先验证数据恢复方案。

## 首次预发布验证

2026-12-01 完成 101 项后端测试、前端及 API 镜像构建、数据库迁移和依赖健康检查。在 390 像素宽的浏览器验证拒答、方案选择、申请恢复及审计查询。使用独立数据库恢复预发布 PostgreSQL 备份，核对迁移版本、申请记录和方案带入事件数量一致。
