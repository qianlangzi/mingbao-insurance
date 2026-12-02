from fastapi import APIRouter, Depends

from app.api.dependencies import auth, container
from app.models import BatchCreateInput, BatchInput, BatchPrepareInput

router = APIRouter(prefix="/api/v1/batch", tags=["批量办理"])


@router.post("/create")
def create(data: BatchCreateInput, actor=Depends(auth), services=Depends(container)):
    return services.batch.create(data, actor)


@router.post("/actions")
def actions(data: BatchInput, actor=Depends(auth), services=Depends(container)):
    return services.batch.actions(data, actor)


@router.post("/prepare")
def prepare(data: BatchPrepareInput, actor=Depends(auth), services=Depends(container)):
    return services.batch.prepare(data, actor)
