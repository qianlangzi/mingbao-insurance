from fastapi import APIRouter, Depends

from app.api.dependencies import auth, container
from app.domain.presenters import public_case
from app.domain.rules import require
from app.models import ActionInput, OfflinePaymentInput, PaymentInput, ResolveInput

router = APIRouter(prefix="/api/v1", tags=["办理流程"])


@router.post("/cases/{case_id}/actions")
def action(case_id: str, data: ActionInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.workflow.action(case_id, actor, data))


@router.post("/cases/{case_id}/handoff/resolve")
def resolve(case_id: str, data: ResolveInput, actor=Depends(auth), services=Depends(container)):
    return public_case(services.handoffs.resolve(case_id, actor, data.note))


@router.post("/cases/{case_id}/payment/offline")
def offline_payment(
    case_id: str,
    data: OfflinePaymentInput,
    actor=Depends(auth),
    services=Depends(container),
):
    return public_case(services.payments.record_offline_payment(case_id, actor, data.reference))


@router.post("/demo/cases/{case_id}/pay")
def demo_pay(case_id: str, data: PaymentInput, actor=Depends(auth), services=Depends(container)):
    require(services.settings.demo_allowed, "演示支付未启用", 404)
    return public_case(services.payments.complete_demo_payment(case_id, actor, data.token))
