from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.exceptions import ApplicationError
from app.infra.tables import leases


class OperationLeases:
    """Short DB transactions acquire a logical lease; no open connection during I/O."""

    def __init__(self, database):
        self.db = database

    @contextmanager
    def acquire(self, resource, seconds=300):
        token = str(uuid4())
        statement = insert(leases).values(
            resource=resource,
            token=token,
            expires_at=datetime.now(UTC) + timedelta(seconds=seconds),
        )
        statement = statement.on_conflict_do_update(
            index_elements=[leases.c.resource],
            set_={
                "token": statement.excluded.token,
                "expires_at": statement.excluded.expires_at,
            },
            where=leases.c.expires_at < func.now(),
        ).returning(leases.c.token)
        with self.db.engine.begin() as connection:
            acquired = connection.execute(statement).scalar_one_or_none()
        if acquired is None:
            raise ApplicationError(
                "此会话正在处理另一项操作，请稍后重试", 409, "OPERATION_IN_PROGRESS"
            )
        try:
            yield token
        finally:
            with self.db.engine.begin() as connection:
                connection.execute(
                    delete(leases).where(leases.c.resource == resource, leases.c.token == token)
                )

    @staticmethod
    def verify(connection, resource, token):
        valid = connection.execute(
            select(leases.c.token)
            .where(
                leases.c.resource == resource,
                leases.c.token == token,
                leases.c.expires_at > func.now(),
            )
            .with_for_update()
        ).scalar_one_or_none()
        if valid is None:
            raise ApplicationError("操作已超时，请刷新后重试", 409, "OPERATION_EXPIRED")
