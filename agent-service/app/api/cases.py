from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response

from app.api.dependencies import auth, container
from app.domain.presenters import public_case
from app.domain.rules import require
from app.models import CreateInput, IdentityInput, PlanInput, VehicleInput
from app.policy.document import render_confirmation

router = APIRouter(prefix="/api/v1/cases", tags=["车辆会话"])


@router.get("")
def cases(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    actor=Depends(auth),
    services=Depends(container),
):
    return services.cases.summaries(actor, limit, offset)


@router.post("")
def create(data: CreateInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.cases.create(actor, data.identifier))


@router.get("/{case_id}")
def detail(case_id: str, actor=Depends(auth), services=Depends(container)):
    return public_case(services.cases.get(case_id, actor))


@router.post("/{case_id}/renewal")
def renewal(case_id: str, data: CreateInput, actor=Depends(auth), services=Depends(container)):
    require(bool(data.identifier), "请输入车牌或车架号", 422)
    return public_case(services.intake.renewal(case_id, actor, data.identifier))


@router.put("/{case_id}/vehicle")
def vehicle(case_id: str, data: VehicleInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.intake.vehicle(case_id, actor, data.model_dump(mode="json")))


@router.put("/{case_id}/plan")
def plan(case_id: str, data: PlanInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.plans.plan(case_id, actor, data.model_dump(mode="json")))


@router.put("/{case_id}/identity")
def identity(case_id: str, data: IdentityInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.intake.identity(case_id, actor, data.model_dump(mode="json")))


@router.get("/{case_id}/policy")
def policy(case_id: str, actor=Depends(auth), services=Depends(container)):
    case = services.cases.get(case_id, actor)
    require(case["policy"], "保单尚未生成", 404)
    return JSONResponse(
        case["policy"],
        headers={
            "Content-Disposition": f'attachment; filename="policy-{case_id[:8]}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{case_id}/policy.pdf")
def policy_pdf(case_id: str, actor=Depends(auth), services=Depends(container)):
    case = services.cases.get(case_id, actor)
    require(case["policy"], "保单尚未生成", 404)
    content = render_confirmation(case, case["policy"], services.settings)
    return Response(
        content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'inline; filename="policy-{case["policy"]["number"]}.pdf"'
            ),
            "Cache-Control": "no-store",
        },
    )
