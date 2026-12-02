from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.dependencies import container
from app.models import STAGES

router = APIRouter(tags=["运行状态"])


@router.get("/health/live")
def live():
    return {"status": "ok"}


@router.get("/health")
@router.get("/health/ready")
def ready(services=Depends(container)):
    checks = {}
    for name, check in [
        ("postgres", services.db.check),
        ("minio", services.objects.check),
        ("milvus", services.vectors.count),
    ]:
        try:
            if check() is False:
                raise ConnectionError("dependency not ready")
            checks[name] = "ok"
        except Exception:
            checks[name] = "unavailable"
    model_services = {}
    if services.settings.rag_generation == "llm":
        try:
            model_services["llm"] = "ok" if services.generator.check() else "unavailable"
        except Exception:
            model_services["llm"] = "unavailable"
    healthy = all(state == "ok" for state in checks.values())
    return JSONResponse(
        {
            "status": "ok" if healthy else "degraded",
            "dependencies": checks,
            "model_services": model_services,
            "provider_mode": services.provider.mode,
            "knowledge_entries": len(services.knowledge.entries)
            if checks["postgres"] == "ok"
            else None,
        },
        status_code=200 if healthy else 503,
    )


@router.get("/api/v1/config")
def config(services=Depends(container)):
    settings = services.settings
    demo = services.provider.mode == "demo"
    native = services.provider.mode == "native"
    rating = getattr(services.provider, "rating", None)
    return {
        "demo": demo,
        "demo_allowed": settings.demo_allowed,
        "auth_mode": "demo" if demo else "token",
        "provider_mode": services.provider.mode,
        "llm_enabled": bool(settings.llm_url and settings.llm_model),
        "stages": STAGES,
        "demo_plates": getattr(services.provider, "demo_plates", []) if demo else [],
        "knowledge_entries": len(services.knowledge.entries),
        "capabilities": {
            "ocr": "vision-model"
            if native and settings.ocr_enabled and settings.ocr_model
            else "manual-input",
            "rating": "rate-table" if native else services.provider.mode,
            "underwriting": "local-rules" if native else services.provider.mode,
            "payment": settings.payment_mode if native else "demo" if demo else "gateway",
            "policy": "confirmation-pdf" if native else services.provider.mode,
        },
        "rate_version": rating.version if rating else None,
        "payment_mode": settings.payment_mode,
        "infrastructure": {
            "database": "postgresql",
            "objects": "minio",
            "vectors": "milvus",
        },
        "rag": services.knowledge.status(),
    }
