"""Probe configured model services and rate table before indexing or starting the app."""

import io
import json

from PIL import Image

from app.core.config import Settings
from app.domain.rating import load_rate_table
from app.providers.model_gateway import ModelGateway, ModelGatewayError

PLACEHOLDER_KEYS = {"", "sk-replace-me", "sk-替换为真实密钥"}


def probe_image():
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), (255, 255, 255)).save(buffer, "PNG")
    return buffer.getvalue()


def main():
    settings = Settings()
    if settings.llm_key in PLACEHOLDER_KEYS:
        raise SystemExit("请先把 agent-service/.env 的 LLM_API_KEY 替换为真实密钥")
    gateway = ModelGateway(settings)
    report = {
        "provider_mode": settings.provider_mode,
        "payment_mode": settings.payment_mode,
        "chat_model": settings.llm_model or None,
        "embedding_model": settings.embedding_model,
        "embedding_dimension": settings.embedding_dimension,
        "reranker": settings.reranker_display,
        "ocr_model": settings.ocr_model if settings.ocr_enabled else "disabled",
        "checks": {},
    }
    try:
        try:
            gateway.chat(
                [{"role": "user", "content": "只输出 JSON 对象 {}"}], max_tokens=32
            )
            report["checks"]["chat"] = "ok"
        except ModelGatewayError as exc:
            report["checks"]["chat"] = f"unavailable: {exc}"
        try:
            vector = gateway.embeddings(["车险知识库连通性检查"])[0]
            report["checks"]["embedding"] = (
                "ok" if len(vector) == settings.embedding_dimension else "dimension mismatch"
            )
        except ModelGatewayError as exc:
            report["checks"]["embedding"] = f"unavailable: {exc}"
        if settings.reranker_enabled:
            try:
                scores = gateway.rerank("车险", ["交强险", "番茄炒蛋"])
                report["checks"]["reranker"] = "ok" if len(scores) == 2 else "unavailable"
            except ModelGatewayError as exc:
                report["checks"]["reranker"] = f"unavailable: {exc}"
        else:
            report["checks"]["reranker"] = "disabled"
        if settings.ocr_enabled and settings.ocr_model:
            try:
                gateway.vision(
                    "只输出 JSON 对象 {}", probe_image(), "image/png", max_tokens=16
                )
                report["checks"]["ocr"] = "ok"
            except ModelGatewayError as exc:
                report["checks"]["ocr"] = f"unavailable: {exc}"
        else:
            report["checks"]["ocr"] = "disabled（改为手工录入）"
    finally:
        gateway.close()
    try:
        table = load_rate_table(settings.rate_table)
        report["rate_table"] = {"version": table["version"], "source": table.get("source")}
    except Exception as exc:  # noqa: BLE001 - report, do not crash the probe
        report["rate_table"] = f"unreadable: {exc}"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    failed = [
        name
        for name, state in report["checks"].items()
        if not (state == "ok" or state.startswith("disabled"))
    ]
    if failed:
        raise SystemExit("模型服务不可用：" + "、".join(failed))
    print("模型服务检查通过。")


if __name__ == "__main__":
    main()
