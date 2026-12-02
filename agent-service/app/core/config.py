"""Settings for remote models and the credential-free lexical embedding provider."""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
LOCAL_EMBEDDING_MODEL = "local-lexical-hash-v1"
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "deploy/.env")


def _text(name, default=""):
    return os.getenv(name, default).strip()


def _integer(name, default):
    return int(os.getenv(name, str(default)))


def _number(name, default):
    return float(os.getenv(name, str(default)))


def _boolean(name, default):
    return _text(name, str(default)).lower() in ("1", "true", "yes", "on")


def _collection_name(model, dimension):
    """Switching embedding model or dimension must never reuse an old vector space."""
    slug = re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_")[:28] or "custom"
    return f"motor_kb_{slug}_{dimension}"


@dataclass
class Settings:
    database_url: str = field(
        repr=False,
        default_factory=lambda: _text("DATABASE_URL")
        or "postgresql+psycopg://insurance:"
        + quote_plus(os.getenv("POSTGRES_PASSWORD", ""))
        + f"@{_text('POSTGRES_HOST', '127.0.0.1')}:{_integer('POSTGRES_PORT', 15432)}/insurance"
    )
    db_schema: str = field(default_factory=lambda: _text("DB_SCHEMA", "public"))
    milvus_uri: str = field(
        default_factory=lambda: _text("MILVUS_URI", "http://127.0.0.1:19530")
    )
    milvus_collection: str = field(default_factory=lambda: _text("MILVUS_COLLECTION"))
    minio_endpoint: str = field(
        default_factory=lambda: _text("MINIO_ENDPOINT", "127.0.0.1:19000")
    )
    minio_access_key: str = field(default_factory=lambda: _text("MINIO_ACCESS_KEY", "insurance"))
    minio_secret_key: str = field(
        repr=False,
        default_factory=lambda: _text("MINIO_SECRET_KEY") or _text("MINIO_ROOT_PASSWORD")
    )
    minio_secure: bool = field(default_factory=lambda: _boolean("MINIO_SECURE", False))
    minio_bucket: str = field(default_factory=lambda: _text("MINIO_BUCKET", "motor-insurance"))

    # Chat / generation service
    llm_url: str = field(default_factory=lambda: _text("LLM_BASE_URL"))
    llm_key: str = field(default_factory=lambda: _text("LLM_API_KEY"), repr=False)
    llm_model: str = field(default_factory=lambda: _text("LLM_MODEL"))
    llm_json_mode: bool = field(default_factory=lambda: _boolean("LLM_JSON_MODE", True))

    # Embedding service (falls back to the chat endpoint and key)
    embedding_provider: str = field(default_factory=lambda: _text("EMBEDDING_PROVIDER", "http"))
    embedding_url: str = field(default_factory=lambda: _text("EMBEDDING_BASE_URL"))
    embedding_key: str = field(default_factory=lambda: _text("EMBEDDING_API_KEY"), repr=False)
    embedding_model: str = field(default_factory=lambda: _text("EMBEDDING_MODEL"))
    embedding_dimension: int = field(default_factory=lambda: _integer("EMBEDDING_DIMENSION", 1024))
    embedding_batch_size: int = field(default_factory=lambda: _integer("EMBEDDING_BATCH_SIZE", 16))

    # Rerank service (optional; RRF fusion still works without it)
    reranker_enabled: bool = field(default_factory=lambda: _boolean("RERANKER_ENABLED", False))
    reranker_url: str = field(default_factory=lambda: _text("RERANKER_BASE_URL"))
    reranker_key: str = field(default_factory=lambda: _text("RERANKER_API_KEY"), repr=False)
    reranker_model: str = field(default_factory=lambda: _text("RERANKER_MODEL"))

    # Shared HTTP behaviour
    model_timeout: float = field(default_factory=lambda: _number("MODEL_TIMEOUT", 60.0))
    model_max_retries: int = field(default_factory=lambda: _integer("MODEL_MAX_RETRIES", 1))
    model_retry_backoff: float = field(default_factory=lambda: _number("MODEL_RETRY_BACKOFF", 0.5))

    rag_min_score: float = field(default_factory=lambda: _number("RAG_MIN_SCORE", 0.35))
    rag_top_k: int = 5
    rag_rerank_threshold: float = field(default_factory=lambda: _number("RAG_RERANK_THRESHOLD", 0.0))
    rag_generation: str = field(default_factory=lambda: _text("RAG_GENERATION", "llm"))
    rag_fallback_extractive: bool = field(
        default_factory=lambda: _boolean("RAG_FALLBACK_EXTRACTIVE", True)
    )
    knowledge_max_concurrency: int = field(
        default_factory=lambda: _integer("KNOWLEDGE_MAX_CONCURRENCY", 4)
    )
    data_dir: Path = field(
        default_factory=lambda: Path(_text("DATA_DIR") or str(ROOT / "data/runtime"))
    )
    provider_mode: str = field(default_factory=lambda: _text("PROVIDER_MODE", "demo"))
    demo_allowed: bool = field(default_factory=lambda: _boolean("DEMO_ALLOWED", False))
    auth_tokens: str = field(default_factory=lambda: _text("AUTH_TOKENS"), repr=False)
    gateway_url: str = field(default_factory=lambda: _text("GATEWAY_URL"))
    gateway_token: str = field(default_factory=lambda: _text("GATEWAY_TOKEN"), repr=False)

    # Native provider: real OCR via a vision model, real rating and underwriting engines.
    ocr_enabled: bool = field(default_factory=lambda: _boolean("OCR_ENABLED", True))
    ocr_model: str = field(default_factory=lambda: _text("OCR_MODEL"))
    ocr_timeout: float = field(default_factory=lambda: _number("OCR_TIMEOUT", 90.0))
    rate_table: Path = field(
        default_factory=lambda: Path(_text("RATE_TABLE") or str(ROOT / "config/rates.json"))
    )
    policy_issuer: str = field(
        default_factory=lambda: _text("POLICY_ISSUER", "车险出单服务台")
    )
    policy_prefix: str = field(default_factory=lambda: _text("POLICY_PREFIX", "TC"))
    payment_mode: str = field(default_factory=lambda: _text("PAYMENT_MODE", "offline"))
    payment_collector: str = field(
        default_factory=lambda: _text("PAYMENT_COLLECTOR", "线下收款")
    )
    max_upload_bytes: int = 20 * 1024 * 1024

    def __post_init__(self):
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL 必须使用 postgresql+psycopg://")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", self.db_schema):
            raise ValueError("非法数据库 schema")
        if self.rag_generation not in ("extractive", "llm"):
            raise ValueError("RAG_GENERATION 必须是 extractive 或 llm")
        if self.rag_generation == "llm" and not (self.llm_url and self.llm_model):
            raise ValueError("LLM 问答需要 LLM_BASE_URL 和 LLM_MODEL")
        if self.provider_mode not in ("native", "http", "demo"):
            raise ValueError("PROVIDER_MODE 必须是 native、http 或 demo")
        if self.demo_allowed != (self.provider_mode == "demo"):
            raise ValueError("仅 PROVIDER_MODE=demo 可启用 DEMO_ALLOWED，且必须显式开启")
        if self.provider_mode == "http" and not self.gateway_url.startswith("https://"):
            raise ValueError("HTTP 适配器需要 HTTPS GATEWAY_URL")
        if self.payment_mode not in ("offline", "disabled", "gateway"):
            raise ValueError("PAYMENT_MODE 必须是 offline、disabled 或 gateway")
        if self.provider_mode == "native" and self.payment_mode == "gateway":
            raise ValueError("在线支付需使用 PROVIDER_MODE=http，native 仅支持线下或禁用")
        if self.payment_mode == "gateway" and not self.gateway_url.startswith("https://"):
            raise ValueError("在线支付需要 HTTPS GATEWAY_URL")
        if self.provider_mode == "native" and not self.ocr_model and not self.llm_model:
            self.ocr_enabled = False
        if self.provider_mode == "native" and self.ocr_enabled:
            self.ocr_model = self.ocr_model or self.llm_model
        _ = self.auth_tokens_map  # validate early; a bad token map must fail at startup
        if self.embedding_provider == "local":
            self.embedding_model = LOCAL_EMBEDDING_MODEL
        elif self.embedding_provider == "http":
            if not (self.embedding_url or self.llm_url):
                raise ValueError("向量服务需要 EMBEDDING_BASE_URL 或 LLM_BASE_URL")
            if not self.embedding_model:
                raise ValueError("向量服务需要 EMBEDDING_MODEL")
        else:
            raise ValueError("EMBEDDING_PROVIDER 必须是 http 或 local")
        if not 1 <= self.embedding_dimension <= 4096:
            raise ValueError("EMBEDDING_DIMENSION 必须在 1..4096")
        if self.embedding_batch_size < 1:
            raise ValueError("EMBEDDING_BATCH_SIZE 必须大于 0")
        if self.model_timeout <= 0 or self.model_max_retries < 0:
            raise ValueError("模型超时与重试次数配置无效")
        if self.knowledge_max_concurrency < 1:
            raise ValueError("KNOWLEDGE_MAX_CONCURRENCY 必须大于 0")
        if self.reranker_enabled and not (self.reranker_url or self.llm_url):
            raise ValueError("重排服务需要 RERANKER_BASE_URL 或 LLM_BASE_URL")
        if self.reranker_enabled and not self.reranker_model:
            raise ValueError("重排服务需要 RERANKER_MODEL")

        self.llm_url = self.llm_url.rstrip("/")
        self.embedding_url = (self.embedding_url or self.llm_url).rstrip("/")
        self.embedding_key = self.embedding_key or self.llm_key
        self.reranker_url = (self.reranker_url or self.llm_url).rstrip("/")
        self.reranker_key = self.reranker_key or self.llm_key
        if not self.milvus_collection:
            self.milvus_collection = _collection_name(
                self.embedding_model, self.embedding_dimension
            )

    @property
    def reranker_display(self):
        return self.reranker_model if self.reranker_enabled else "disabled"

    @property
    def strategy(self):
        return "dense_bm25_rrf_rerank" if self.reranker_enabled else "dense_bm25_rrf"

    @property
    def auth_tokens_map(self):
        """Server-issued access tokens for non-demo login; never exposed to clients."""
        if not self.auth_tokens:
            return {}
        try:
            parsed = json.loads(self.auth_tokens)
        except json.JSONDecodeError as exc:
            raise ValueError("AUTH_TOKENS 必须是 JSON 对象") from exc
        if not isinstance(parsed, dict):
            raise ValueError("AUTH_TOKENS 必须是 JSON 对象")
        for token, actor in parsed.items():
            if not isinstance(token, str) or not token or not isinstance(actor, dict):
                raise ValueError("AUTH_TOKENS 的键必须是令牌、值必须是身份对象")
            if actor.get("role") not in ("customer", "salesperson", "auditor") or not isinstance(
                actor.get("salesperson_id"), str
            ) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", actor["salesperson_id"]):
                raise ValueError("AUTH_TOKENS 身份需要合法 role 与 salesperson_id")
            if actor.get("id") is not None and (
                not isinstance(actor["id"], str)
                or not re.fullmatch(r"[A-Za-z0-9_:.@-]{1,100}", actor["id"])
            ):
                raise ValueError("AUTH_TOKENS 身份 id 格式无效")
        return parsed
