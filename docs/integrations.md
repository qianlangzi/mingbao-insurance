# 外部接口接入契约

`app/providers/` 定义 `NativeProvider`、`HttpProvider` 和 `DemoProvider`。`native` 在本机完成证件识别、计费、核保与出单，不需要业务网关；`http` 把请求发送到你提供的聚合网关，网关负责适配各家供应商协议；`demo` 仅用于演示。以下为本项目定义的契约，不是对任何保司现有 API 的假定。

## 配置与调用

```dotenv
PROVIDER_MODE=http
GATEWAY_URL=https://your-gateway.example.com/motor
GATEWAY_TOKEN=your-server-side-token
```

所有操作使用 `POST`，20秒超时；认证使用 `Authorization: Bearer ...`。写操作带 `Idempotency-Key`。适配器不自动重试付费/出单动作；用户重试时用相同订单键向服务方核验。生产网关必须支持幂等键和支付原子取消。

演示模式下 `/auth/demo` 可自选角色；`DEMO_ALLOWED=false` 会禁用该端点与演示支付端点。正式模式改用 `/auth/token`，令牌由服务端 `AUTH_TOKENS` 配置，身份不可由客户端指定。生产部署仍应替换为企业 IdP/OIDC，并在服务端绑定用户、角色、业务员与机构。

## 操作表

| 路径 | 请求主要字段 | 响应主要字段 |
| --- | --- | --- |
| `/ocr` | `case_id, kind, content_base64` | `fields`，匹配 VehicleInput/IdentityInput；`needs_review=true` |
| `/renewal` | `identifier, actor_id, actor_role, salesperson_id` | `vehicle, plan, previous_policy_number, expires_on, documents_verified=true` |
| `/quote` | `case_id, vehicle, identity, plan, salesperson_id` | `id, items, premium_cents, tax_cents, total_cents, expires_at` |
| `/underwrite` | `case_id, quote, documents[{kind,mime,content_base64}]` | `status=approved/needs_material/rejected, reason, required_documents` |
| `/payments` | `case_id, quote_id, amount_cents` | `id, quote_id, amount_cents, status=pending, url`（HTTPS） |
| `/payments/query` | `id` | `id, quote_id, amount_cents, status=pending/paid` |
| `/payments/cancel` | `id` | `id, status=cancelled/paid`；已付订单不可取消 |
| `/policies` | `case_id, payment_id, quote_id` | `number, issued_at, demo=false` |
| `/handoffs` | `case_id, salesperson_id, reason` | `id, status, created_at` |

所有金额使用整数分。保额使用整数元。时间使用带时区的 ISO 8601 格式，业务日期使用中国时区。

续保网关根据服务端传入的客户身份或业务员归属鉴权后返回历史资料。车牌号和车架号用于定位车辆，访问范围以身份授权为准。

### 报价示例

```json
{
  "id": "provider-quote-id",
  "items": [
    {"code": "compulsory", "name": "交强险", "premium_cents": 95000},
    {"code": "third_party", "name": "第三者责任险", "premium_cents": 80000}
  ],
  "premium_cents": 175000,
  "tax_cents": 0,
  "total_cents": 175000,
  "expires_at": "2026-11-14T23:00:00+08:00",
  "demo": false
}
```

示例只说明字段类型，数值不作为费率。应用检查分项合计、保费加税合计、险种匹配与有效期。支付回查核对订单号、报价号与金额，前端跳转返回不能直接改变订单的支付状态。

## 演示环境与后续扩展

- `DemoProvider` 的核保场景由演示界面选择；`NativeProvider` 由 `app/domain/underwriting.py` 的规则判定；`HttpProvider` 由保司响应决定。
- HttpProvider 向核保网关发送材料内容，不把本机文件路径交给服务方。
- 外部人工平台的处理回调、支付回调验签、电子签名与正式 PDF 下载需要在选定供应商协议后添加。当前支付采用服务端主动查询；人工处理通过本地业务员界面完成。
- 当前保单期限为已确认起保日0点至下一周年前一天23:59:59。真实接口应补充并采用保司签发的准确起止时刻、正式条款版本与电子保单地址。
- 上传文件20MB上限属于应用层读取校验；面向公网部署时应同时配置反向代理请求体限制、身份认证、材料存储权限及保留周期。

## 第三方模型服务

`app/providers/model_gateway.py` 是所有模型调用的唯一出口，三项能力都要 OpenAI 兼容接口：

| 能力 | 端点 | 用途 |
| --- | --- | --- |
| chat | `POST /v1/chat/completions` | 知识问答生成（`app/rag/generation.py`）与方案意图提取（`app/agents/llm.py`） |
| embedding | `POST /v1/embeddings` | 导入时批量向量化、查询时单条向量化 |
| rerank | `POST /v1/rerank` | 对候选原文重新打分，返回 `results[].index` 与 `relevance_score` |

统一处理 Bearer 凭证、`MODEL_TIMEOUT`、429/5xx 退避重试、维度校验与响应解析。`/v1/models` 只用于能力探测，网关不提供该路由也不判定为故障。

`app/agents/llm.py` 请求 JSON 结构化提案，不向模型发送证件文件或身份字段；知识问答会把检索到的知识原文与用户提问发送给服务商。解析失败回退到规则与知识检索；模型无权直接确认方案或改变付款、核保状态。关闭 JSON mode 时仍会尝试从纯文本中提取 JSON 对象。
