from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import Field, model_validator

from app.api.chat import stream_reply
from app.api.dependencies import auth, container
from app.domain.presenters import public_case
from app.models import Input

router = APIRouter(prefix="/api/v1/advisor", tags=["保险顾问"])


class ConsultationInput(Input):
    intent: Literal["clause", "compare"] = "clause"
    question: str = Field(default="", max_length=1000)
    insurer: Literal["平安", "人保", "太平洋"] | None = None

    @model_validator(mode="after")
    def require_question_for_clause(self):
        if self.intent == "clause" and not self.question:
            raise ValueError("请输入要查询的条款问题")
        return self


class SelectionInput(Input):
    option_id: str = Field(max_length=60)
    insurer: Literal["平安", "人保", "太平洋"]
    start_date: date
    evidence_id: UUID | None = None


@router.get("/consultations")
def recent(actor=Depends(auth), services=Depends(container)):
    return services.advisor.recent(actor)


@router.post("/consultations")
def consult(
    data: ConsultationInput,
    stream: bool = Query(False),
    actor=Depends(auth),
    services=Depends(container),
):
    result = services.advisor.consult(actor, data)
    return stream_reply(result, result["answer"]) if stream else result


@router.post("/consultations/{consultation_id}/application")
def apply(
    consultation_id: UUID,
    data: SelectionInput,
    actor=Depends(auth),
    services=Depends(container),
):
    return public_case(services.advisor.apply(actor, str(consultation_id), data))


@router.get("/consultations/{consultation_id}/sources/{chunk_id}")
def source(
    consultation_id: UUID,
    chunk_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    actor=Depends(auth),
    services=Depends(container),
):
    return services.advisor.evidence(actor, str(consultation_id), chunk_id)
