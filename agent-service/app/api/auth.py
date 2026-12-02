from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.api.dependencies import authenticated, container
from app.domain.rules import require
from app.models import LoginInput

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])


class TokenInput(BaseModel):
    token: str = Field(min_length=1, max_length=200)


@router.post("/demo")
def login(data: LoginInput, services=Depends(container)):
    require(
        services.settings.demo_allowed and services.provider.mode == "demo",
        "演示登录未启用",
        404,
    )
    return services.auth.login(data.role, data.salesperson_id)


@router.post("/token")
def login_with_token(data: TokenInput, services=Depends(container)):
    return services.auth.login_with_token(data.token)


@router.get("/me")
def me(actor=Depends(authenticated)):
    return actor


@router.post("/logout")
def logout(
    authorization: str = Header(default=""),
    actor=Depends(authenticated),
    services=Depends(container),
):
    services.auth.logout(authorization[7:], actor)
    return {"ok": True}
