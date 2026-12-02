import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select

from app.core.exceptions import ApplicationError
from app.infra.tables import sessions
from app.repositories import audit


class AuthRepository:
    """Demo login self-selects a role; token login uses server-issued identities."""

    def __init__(self, database, tokens=None, *, demo_allowed=False):
        self.db = database
        self.tokens = tokens or {}
        self.demo_allowed = demo_allowed

    def login(self, role, salesperson_id):
        actor = {
            "id": f"{role}-{salesperson_id}",
            "role": role,
            "salesperson_id": salesperson_id,
            "name": "演示客户" if role == "customer" else "演示业务员",
        }
        return self._issue(actor, demo=True)

    def login_with_token(self, token):
        if not self.tokens:
            raise ApplicationError("服务端未配置访问令牌，请联系管理员", 503)
        actor = self.tokens.get(token)
        if not actor:
            raise ApplicationError("访问令牌无效", 401)
        identity = {
            "id": actor.get("id") or f"{actor['role']}-{actor['salesperson_id']}",
            "role": actor["role"],
            "salesperson_id": actor["salesperson_id"],
            "name": actor.get("name") or actor["salesperson_id"],
        }
        return self._issue(identity, demo=False)

    def _issue(self, actor, demo):
        token = secrets.token_urlsafe(40)
        with self.db.engine.begin() as connection:
            connection.execute(
                insert(sessions).values(
                    token_hash=self.hash(token),
                    actor={**actor, "_demo": demo},
                    expires_at=datetime.now(UTC) + timedelta(hours=12),
                )
            )
            audit.record(connection, actor, "login", evidence={"demo": demo})
        return {"token": token, "user": actor, "demo": demo}

    @staticmethod
    def hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def actor(self, token):
        with self.db.engine.connect() as connection:
            row = (
                connection.execute(
                    select(sessions).where(sessions.c.token_hash == self.hash(token))
                )
                .mappings()
                .first()
            )
        if not row or row["expires_at"] <= datetime.now(UTC):
            raise ApplicationError("请重新登录", 401)
        actor = row["actor"]
        # Legacy sessions did not record origin. Require a fresh sign-in outside demo mode.
        if actor.pop("_demo", None) is not False and not self.demo_allowed:
            raise ApplicationError("请重新登录", 401)
        return actor

    def logout(self, token, actor):
        with self.db.engine.begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.token_hash == self.hash(token)))
            audit.record(connection, actor, "logout")
