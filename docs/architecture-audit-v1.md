# 当前实现的基础设施审计

核对时间：2026-11-14。范围：当前 `insurance` 工作区、运行中的8001/5173服务，以及课程源码的部署和 RAG 模块。

## 当前运行方式

```mermaid
flowchart TD
    Browser[浏览器] --> Vite[本机 Node / Vite :5173]
    Vite -->|/api 代理| API[本机 Python .venv / Uvicorn / FastAPI :8001]
    API --> Graph[LangGraph 两节点：规则路由 → 响应]
    API --> SQLite[本地 SQLite：会话与整单 JSON]
    API --> Upload[本地私有 uploads 目录]
    Graph --> JSON[knowledge.json：307条知识原文]
    API --> Demo[固定样例 OCR / 模拟报价核保 / 模拟支付]
```

`scripts/dev.py` 使用 `subprocess.Popen` 启动两个本机进程。后端使用 uv 管理的 Python 3.12 虚拟环境；前端使用 Node 和 Vite 开发服务器。没有容器部署、Nginx 生产入口或进程守护。`uv` 是 Python 环境和依赖管理工具，不承担容器功能。

本机 Docker Desktop/Engine 已安装且运行正常。当前应用没有使用 Docker；这不是环境不可用导致的限制。

## 存储与数据库

| 内容 | 实际位置 / 实现 |
| --- | --- |
| 业务数据库 | `agent-service/data/runtime/insurance.sqlite3`，SQLite，启用 WAL |
| 登录会话 | `sessions` 表：令牌哈希、演示身份 JSON、过期时间 |
| 车辆办理会话 | `cases` 表：ID、归属用户、业务员、更新时间和 `data TEXT` |
| 车辆、身份、方案、消息、支付、保单、事件 | 全部打包存入同一 `cases.data` JSON；没有各业务实体独立表 |
| 上传材料 | `agent-service/data/runtime/uploads/<case_id>/`；文件名采用随机 ID，元信息存入会话 JSON |
| 源知识库 | 根目录 `3.业务员出单知识库.xlsx` |
| 导入知识 | `agent-service/data/knowledge.json`；服务启动时整体加载到进程内存 |

当前没有连接 MySQL、PostgreSQL、Redis、Milvus 或对象存储。SQLite WAL 文件也是本机数据库文件，不是独立数据库服务。

主要工程缺项：没有数据库迁移工具、业务实体外键/唯一性约束、独立支付账本或数据库备份恢复流程；上传材料采用本机文件保存，没有对象存储生命周期。`Repository.edit()` 使用 `BEGIN IMMEDIATE`，部分外部调用发生在该写事务内，慢 OCR/模型/报价调用会长时间占用数据库写锁。这需要在多车并发前调整事务边界。

## 知识检索与 RAG

`KnowledgeBase.search()` 在307条记录中逐条匹配：

1. 对查询去空格和标点，切成相邻两个字符的片段。
2. 统计片段在条目中出现的比例，给口语别名和整句匹配加分。
3. 按得分排序，返回原始工作表和行号。

聊天中的 `terminology()` 只取“险种口语速查”“保司口语映射”“场景口语”三个工作表，随后拼接原文回复。

这是可溯源的词面检索，没有 embedding、向量索引、语义召回、reranker 或检索证据驱动的模型生成链。原有“307条导入成功”只证明数据导入，不证明语义检索质量或 RAG 效果。

课程源码中已经存在 PostgreSQL 父块存储、Milvus 子块向量检索和 reranker 的实现，当前项目没有迁移这一条完整链路。

## OCR 与 Agent 实际状态

- `DemoProvider.ocr(kind, content, case)` 不读取 `content` 的像素或文字。上传图片只经过图片格式校验，字段来自 `sample_vehicle()` 和 `sample_identity()`。
- 身份证背面、行驶证副页的演示 OCR 返回空字段；没有真实的证件分类、识别置信度、有效期提取或正反面一致性校验。
- `HttpProvider.ocr()` 是向自定义网关发送图片的调用位置；目前没有对接具体供应商或本地 OCR 引擎。
- 当前运行配置 `provider_mode=demo`、`llm_enabled=false`。对话主要由正则规则与本地检索处理。
- LangGraph 已实际使用，但只有路由和响应两个节点。业务进度通过 SQLite 的会话 JSON 保存，未使用课程的 PostgreSQL Checkpointer、图级持久化 interrupt/resume。
- 可选模型调用只提取结构化方案修改；不是完整的工具调用与 RAG 回答链。OCR、LLM、embedding 与保司能力目前也没有独立的健康状态面板。

## 应补齐的工程路径

| 优先级 | 改造 | 可验收结果 |
| --- | --- | --- |
| P0 | 修复中文输入法兼容及错误提示 | 浏览器 IME 组合、候选字提交和完整车牌创建通过；对应本轮代码修复 |
| P1 | 迁移课程 Docker Compose 与 PostgreSQL 持久化层 | 独立项目网络/卷、数据库迁移、健康检查、重启恢复；不影响课程原服务 |
| P1 | 拆分会话、车辆、材料、方案、报价、订单、保单和工单数据 | 业务约束落在数据库；远端调用不占用长写事务；并发与幂等用例通过 |
| P1 | 独立 OCR 服务/适配器，使用真实识别引擎 | 多张不同样例图片返回不同字段；包含双面证件、低质量图片与人工纠正验证 |
| P1 | 恢复可配置 embedding + Milvus 检索 + 重排 + 引用回答 | 术语、同义表达、场景问题、无答案问题均有检索评测；明确区分词面回退与向量模式 |
| P2 | 明确大模型、OCR、embedding、reranker、保司、支付各自配置 | 单项服务失败时报告能力状态；不静默切成固定数据 |
| P2 | 真实认证、授权、文件存储与异步任务 | 服务端可信业务员归属、上传权限、任务重试和审计记录 |
| P2 | 接保司报价/核保、支付核验、签名与正式保单 | 使用供应商测试环境和真实协议完成联调；金额与订单校验可追溯 |

表内 P1/P2 是后续改造项，当前尚未实施。容器化本身只解决部署和依赖隔离，数据模型、事务、真实识别和检索质量需要分别实现和验证。

## 测试范围修正

此前22项后端测试覆盖状态机、权限和模拟接口流程；浏览器流程测试主要通过 `fill()` 直接填入完整文字。它们没有验证输入法组合过程、真实 OCR、语义召回、模型回答依据、外部协议、并发压测和备份恢复。

本轮增加 `scripts/test_vehicle_input.py`，通过浏览器 CDP 的 `Input.imeSetComposition` / `Input.insertText` 复现并验证拼音组合输入，避免再次用字符串填充测试代替 IME 测试。
