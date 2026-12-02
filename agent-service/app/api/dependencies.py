from fastapi import Depends, Header, Request

from app.domain.rules import require


def container(request: Request):
    return request.app.state.container


def authenticated(authorization: str = Header(default=""), services=Depends(container)):
    require(authorization.startswith("Bearer "), "请先登录", 401)
    return services.auth.actor(authorization[7:])


def auth(actor=Depends(authenticated)):
    require(actor["role"] in ("customer", "salesperson"), "此账号仅用于审计", 403)
    return actor
