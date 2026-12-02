# 启动、迁移与恢复

环境：Docker Desktop（Linux 容器）、Python 3.12、uv、Node.js，以及可用的第三方模型服务凭证。应用服务只绑定本机回环地址。

## 模型服务配置

复制 `agent-service/.env.example` 到 `agent-service/.env`，把 `LLM_API_KEY` 的占位值替换为真实密钥。任意提供 OpenAI 兼容 `/v1/chat/completions`、`/v1/embeddings`、`/v1/rerank` 的服务商都可用；示例配置取硅基流动 SiliconFlow，一套地址与密钥覆盖三项能力。

| 变量 | 说明 |
| --- | --- |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 生成与意图提取。`LLM_JSON_MODE=false` 可关闭 JSON mode，仍会解析模型输出中的 JSON 对象 |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` | 留空时沿用 LLM 的地址与密钥 |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSION` | 必须与服务商输出维度一致；换值后必须重建索引 |
| `RERANKER_ENABLED` / `RERANKER_MODEL` | 关闭后检索回退 dense + BM25 + RRF |
| `MODEL_TIMEOUT` / `MODEL_MAX_RETRIES` / `MODEL_RETRY_BACKOFF` | 统一超时与 429/5xx 退避重试 |
| `KNOWLEDGE_MAX_CONCURRENCY` | 并发检索上限（默认 4），避免打满服务商限流 |
| `RAG_FALLBACK_EXTRACTIVE` | 生成模型故障时回退原文摘录，默认开启 |
| `RAG_MIN_SCORE` / `RAG_RERANK_THRESHOLD` | 按所选模型的分数分布重新标定 |
| `MILVUS_COLLECTION` | 留空时按「模型名+维度」自动命名，避免串用旧向量 |
| `OCR_ENABLED` / `OCR_MODEL` / `OCR_TIMEOUT` | 证件识别用的视觉模型；`OCR_MODEL` 留空回退 `LLM_MODEL`，都不可用时自动改为手工录入 |
| `RATE_TABLE` / `POLICY_ISSUER` / `POLICY_PREFIX` | 费率表路径（默认 `config/rates.json`）、出单主体名、确认书编号前缀 |
| `PAYMENT_MODE` / `PAYMENT_COLLECTOR` | `offline` 线下登记 / `disabled` 关闭收款 / `gateway` 外部网关；收款方式说明 |

密钥只在服务端 `.env`（已被 `.gitignore` 排除），不进入前端。知识原文与用户提问会发送到所选服务商，正式业务使用前须完成数据合规确认。

## 运行模式

| 项 | `native`（默认） | `http` | `demo` |
| --- | --- | --- | --- |
| `PROVIDER_MODE` / `DEMO_ALLOWED` | `native` / `false` | `http` / `false` | `demo` / **必须** `true` |
| 业务网关 | 不需要 | `GATEWAY_URL` 必须 HTTPS | 不需要 |
| 登录 | `POST /auth/token` + `AUTH_TOKENS` | 同左 | `POST /auth/demo` 自选角色 |
| 证件识别 | 视觉模型，失败明确报错 | 网关 | 固定样例 |
| 报价 | `config/rates.json` 计算 | 网关 | 测试算法 |
| 核保 | 本地规则引擎 | 网关 | 场景开关 |
| 收款 | `PAYMENT_MODE=offline` 业务员登记凭证 | 网关 | 模拟支付 |
| 出单 | 投保确认书 PDF | 保司保单号 | DEMO 保单 |
| 演示端点 | 404 | 404 | 可用 |

`AUTH_TOKENS` 为 JSON 对象，键是访问令牌，值是身份：`{"<token>":{"role":"customer","salesperson_id":"S001","name":"张三"}}`。令牌只在服务端保存，不进入前端构建产物；正式环境应替换为企业 IdP/OIDC。未配置令牌时无法登录，这是有意的：没有身份就没有出单权限。

演示模式未显式开启时 `Settings` 会在启动阶段报错，避免生产部署误开假数据。

## 费率表与核保规则

`agent-service/config/rates.json` 是唯一的保费来源，报价结果带 `rate_version` 与逐项 `basis`（基准、系数、保额），可逐条追溯。出厂值是打通计算链路的基线条数，**对正式业务报价前必须替换为保险公司备案费率表**并同步改 `version`，改表后无需重启（每次启动读取）。

核保规则在 `app/domain/underwriting.py`，用申请人的真实数据判断，命中即转人工或要求补件：

| 规则 | 结果 |
| --- | --- |
| 车龄 ≥ 15 年且投保车损 | 拒保转人工 |
| 核定座位 > 9 | 补件/专项核保 |
| 上年出险 > 2 次 | 人工复核出险记录 |
| 改装车辆 | 拒保转人工 |
| 过户未满 30 天且无过户凭证 | 补过户凭证 |
| 起保日与现有交强险重叠 | 提示重复投保，需调整 |
| 行驶证在起保日前过期或不足 90 天 | 要求换证 |
| 缺失行驶证/身份证影像 | 列出缺失项 |
| 新能源无电池类型、贷款无贷款机构 | 补件 |

改规则直接改该文件并补测试，不需要改数据库。

## 收款与出单

`PAYMENT_MODE=offline` 时，创建订单只产生收款单号与金额；业务员在收银台页面填入住账凭证号（银行流水/收款单号）后，后端记录 `reference`、登记人与时间，再核对金额一致才允许出单。`disabled` 模式直接拒绝创建订单并提示线下处理。

出单产出投保确认书 PDF（`GET /api/v1/cases/{id}/policy.pdf`），含承保要素、逐项保费依据、核保结论、费率版本与收款凭证。**没有保司接口就无法签发法定保单**，确认书明确声明保险责任自保司承保起算；接入保司后切 `http` 模式即可返回真实保单号。

## 启动

在项目根目录运行 `./start.ps1`。脚本依次初始化随机本地凭证、启动容器、安装锁定依赖、执行 Alembic、检查模型服务连通性（`scripts.check_models`）、增量导入知识，然后启动前后端。不再下载模型权重、不再启动 Ollama。

只初始化环境：`./setup.ps1`。若 `check_models` 失败，先核对 `.env` 的地址、密钥、模型名和 `EMBEDDING_DIMENSION`。

后续快速启动：`./agent-service/.venv/Scripts/python.exe scripts/dev.py`。此命令要求容器、依赖及知识索引已初始化。

`Ctrl+C` 停止该启动器管理的应用进程。容器单独停止：

```powershell
docker compose -f deploy/compose.yml stop
docker compose -f deploy/compose.yml up -d --wait
```

`stop` 保留数据卷。不要把 `down -v` 当作普通停止操作，它会删除数据卷。

## 凭证和健康检查

- `deploy/.env`：首次生成的 PostgreSQL/MinIO 随机凭证；不提交版本管理。
- `agent-service/.env`：模型地址、密钥、维度和业务网关配置；优先于默认配置。
- `/health/live`：应用存活；`/health/ready`：检查 PostgreSQL、MinIO、Milvus，核心依赖故障返回503。模型服务状态单独放在 `model_services`，第三方抖动不会让整个服务不可用。
- 日志：`output/backend.log`、`frontend.log`；容器日志：`docker compose -f deploy/compose.yml logs --tail 100`。

## 更换模型后的重建流程

```powershell
cd agent-service
uv run python -m scripts.check_models
uv run python -m scripts.index_knowledge --source ./knowledge/approved.xlsx
uv run python -m scripts.evaluate_rag --profile live
```

`index_knowledge` 会用新的 `EMBEDDING_MODEL` 生成新 revision，写入新的 Milvus collection，并在向量数量校验通过后切换 active_revision。`evaluate_rag` 报告 12 个回归问题的 hit@3，据此调整 `RAG_MIN_SCORE` 与 `RAG_RERANK_THRESHOLD`。旧 collection 可保留用于回滚，确认无误后再清理。

无真实凭证时可先启动 `agent-service/.venv/Scripts/python.exe tests/tools/mock_model_server.py --port 11436 --dimension 1024`（在 `agent-service` 目录下），并在同一终端用环境变量把 `LLM_BASE_URL` 指向 `http://127.0.0.1:11436/v1` 做离线链路验证。mock 向量不是语义模型，不能用于质量评测。

## 知识更新

```powershell
cd agent-service
uv run python -m scripts.index_knowledge --source ./knowledge/approved.xlsx
uv run python -m scripts.index_knowledge --source ./knowledge/additional-clauses.md
```

文件名是逻辑知识来源的标识，同名更新会产生新版本。不同知识源应使用不同文件名。目前不直接解析扫描 PDF；先经过真实 OCR/文档解析器再导入文本。离线 JSON 导出脚本与 `data/knowledge.json` 已移除，服务检索只读取 PostgreSQL 与 Milvus。

## 从旧版 SQLite 迁移

先停止旧版前后端，防止迁移快照之后继续产生旧数据。首次初始化可运行 `./setup.ps1 -MigrateLegacy`，或在 agent-service 下运行：

```powershell
uv run python -m scripts.migrate_sqlite
```

脚本以只读方式打开旧数据库，先用 SQLite backup API 生成一致快照，再导入 PostgreSQL，上传材料到 MinIO。保留会话ID、版本、归属、消息、支付、保单及令牌哈希。已有ID跳过，支持中断后重跑；不覆盖目标库的新状态。原数据库、原材料和 `data/runtime/backups/` 中的快照均保留。

本次已导入13条旧会话和20份材料。后续测试会另外创建有独立业务员编号的演示会话。

## 备份与恢复

数据库逻辑备份（在工作区根目录）：

```powershell
docker compose -f deploy/compose.yml exec -T postgres pg_dump -U insurance -d insurance -Fc -f /tmp/motor-backup.dump
docker compose -f deploy/compose.yml cp postgres:/tmp/motor-backup.dump output/motor-backup.dump
```

不要只备份 PostgreSQL：MinIO 的 `documents/` 对象是原始证件材料，必须同步备份 `motor-insurance_minio_data` 卷或对该私有桶做对象复制。`knowledge/` 包含版本化源文件。Milvus 索引可由知识源重建，重建需要匹配 embedding 模型、维度与切分版本。生产环境需增加定时备份、保留策略与恢复演练。

恢复应先在独立数据库/对象存储验证，不覆盖运行中的库。使用 `pg_restore --no-owner` 导入备份、还原 MinIO 对象、指向目标数据库和桶，再重建知识索引并核查会话数、材料摘要和有效版本。回滚到旧应用仅恢复迁移时点的快照，无法包含迁移后新产生的办理记录。

## 验证命令

```powershell
cd agent-service
uv run ruff check app tests scripts
uv run pytest -q
uv run python -m scripts.check_models
uv run python -m scripts.evaluate_rag
uv run python -m scripts.verify_native_flow --base-url http://127.0.0.1:11436/v1
cd ..\frontend
npm run build
cd ..
python scripts/test_vehicle_input.py
python scripts/smoke_browser.py
```

后端集成测试使用随机 PostgreSQL schema、独立测试桶和伪造的 embedding / rerank / chat 适配器，不需要模型凭证，结束后清理自己创建的数据；语义召回质量由 `evaluate_rag` 在真实模型服务上单独评测。业务网关在演示模式下使用 `DemoProvider`，正式模式使用 `HttpProvider`；测试不依赖模型凭证，也不依赖演示数据。
