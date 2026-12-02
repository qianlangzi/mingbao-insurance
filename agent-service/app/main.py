from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.api import advisor, audit, auth, batch, cases, chat, documents, knowledge, system, workflow
from app.api.errors import register_errors
from app.bootstrap import Container
from app.core.config import Settings
from app.repositories.audit import request_id


def create_app(settings=None, provider=None, embedding=None, reranker=None, models=None):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        app.state.container = await run_in_threadpool(
            Container, settings, provider, embedding, reranker, models
        )
        try:
            yield
        finally:
            await run_in_threadpool(app.state.container.close)

    app = FastAPI(title="明保｜AI 保险顾问与投保平台", version="0.3.0", lifespan=lifespan)

    @app.middleware("http")
    async def correlate_request(request, call_next):
        value = str(uuid4())
        token = request_id.set(value)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = value
            return response
        finally:
            request_id.reset(token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )
    register_errors(app)
    for module in (system, auth, cases, documents, workflow, chat, knowledge, batch, advisor, audit):
        app.include_router(module.router)
    return app


app = create_app()
