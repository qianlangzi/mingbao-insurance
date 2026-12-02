from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response

from app.api.dependencies import auth, container
from app.domain.presenters import public_case

router = APIRouter(prefix="/api/v1/cases", tags=["材料"])


@router.post("/{case_id}/documents")
def upload(
    case_id: str,
    kind: str = Form(...),
    file: UploadFile = File(...),
    actor=Depends(auth),
    services=Depends(container),
):
    content = file.file.read(services.settings.max_upload_bytes + 1)
    return public_case(services.documents.upload(case_id, actor, kind, file.filename, content))


@router.get("/{case_id}/documents/{kind}")
def download(case_id: str, kind: str, actor=Depends(auth), services=Depends(container)):
    document, content = services.documents.download(case_id, actor, kind)
    return Response(
        content,
        media_type=document["mime"],
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(document["name"]),
            "X-Content-Type-Options": "nosniff",
        },
    )
