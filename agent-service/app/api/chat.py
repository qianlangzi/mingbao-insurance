import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.api.dependencies import auth, container
from app.models import MessageInput

router = APIRouter(prefix="/api/v1/cases", tags=["Agent 对话"])


@router.post("/{case_id}/messages")
def message(
    case_id: str,
    data: MessageInput,
    stream: bool = Query(False),
    actor=Depends(auth),
    services=Depends(container),
):
    result = services.chat.chat(case_id, actor, data.message)
    return stream_reply(result, result["reply"]) if stream else result


def stream_reply(result, reply):
    def events():
        yield ("event: message\ndata: " + json.dumps(reply, ensure_ascii=False) + "\n\n")
        yield ("event: additional_info\ndata: " + json.dumps(result, ensure_ascii=False) + "\n\n")
        yield 'event: done\ndata: "END"\n\n'

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
