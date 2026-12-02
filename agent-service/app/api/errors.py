import logging

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from minio.error import S3Error
from pymilvus import MilvusException
from sqlalchemy.exc import SQLAlchemyError
from urllib3.exceptions import HTTPError

from app.core.exceptions import ApplicationError

logger = logging.getLogger(__name__)


def register_errors(app):
    @app.exception_handler(ApplicationError)
    async def business_error(request, exc):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.exception_handler(RequestValidationError)
    async def input_error(request, exc):
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "message": "；".join(
                    " / ".join(str(v) for v in e["loc"][1:])
                    + "："
                    + e["msg"].removeprefix("Value error, ")
                    for e in exc.errors()
                ),
            },
        )

    async def infrastructure_error(request, exc):
        logger.error("Infrastructure request failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={
                "code": "INFRASTRUCTURE_UNAVAILABLE",
                "message": "基础服务暂时不可用，请稍后重试",
            },
        )

    for error in (SQLAlchemyError, MilvusException, S3Error, HTTPError):
        app.add_exception_handler(error, infrastructure_error)
