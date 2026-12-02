from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.dependencies import auth, container

router = APIRouter(prefix="/api/v1/knowledge", tags=["RAG 知识库"])


class QuestionInput(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    sheet: str | None = None
    source_id: str | None = None
    reviewed_only: bool = False


@router.get("")
def search(
    q: str = Query(min_length=1, max_length=200),
    sheet: str | None = None,
    source_id: str | None = None,
    reviewed_only: bool = False,
    actor=Depends(auth),
    services=Depends(container),
):
    return {
        "items": services.knowledge.search(
            q,
            sheet=sheet,
            source_id=source_id,
            reviewed_only=reviewed_only,
            include_internal=actor["role"] == "salesperson",
        ),
        "total_entries": len(services.knowledge.entries),
        "strategy": services.knowledge.strategy,
    }


@router.post("/answer")
def answer(data: QuestionInput, actor=Depends(auth), services=Depends(container)):
    return services.knowledge.answer(
        data.question,
        sheet=data.sheet,
        source_id=data.source_id,
        reviewed_only=data.reviewed_only,
        include_internal=actor["role"] == "salesperson",
    )


@router.get("/status")
def status(actor=Depends(auth), services=Depends(container)):
    return services.knowledge.status()


@router.get("/sources")
def sources(actor=Depends(auth), services=Depends(container)):
    return {
        "items": [
            {k: v for k, v in source.items() if k != "object_key"}
            for source in services.knowledge_repository.active()
        ]
    }
