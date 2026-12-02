from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.api.dependencies import authenticated, container
from app.domain.rules import require
from app.repositories import audit

router = APIRouter(prefix="/api/v1/audit", tags=["业务审计"])


@router.get("/cases/{case_id}/events")
def case_events(
    case_id: UUID,
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    export: bool = False,
    actor=Depends(authenticated),
    services=Depends(container),
):
    require(actor["role"] == "auditor", "需要审计权限", 403)
    resource = str(case_id)
    with services.db.engine.begin() as connection:
        rows = audit.timeline(connection, resource, limit, offset)
        audit.record(
            connection,
            actor,
            "audit_exported" if export else "audit_read",
            case_id=resource,
            evidence={"limit": limit, "offset": offset, "row_count": len(rows)},
        )
    headers = {"Cache-Control": "no-store"}
    if export:
        headers["Content-Disposition"] = f'attachment; filename="{case_id}-audit.json"'
    return JSONResponse(
        jsonable_encoder({"items": rows}),
        headers=headers,
    )
