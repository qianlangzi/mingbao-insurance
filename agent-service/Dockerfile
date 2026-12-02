FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/agent/.venv/bin:$PATH"

WORKDIR /srv/agent
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.12.5 \
    && uv sync --locked --no-dev --no-install-project \
    && useradd --system --create-home --uid 10001 mingbao

COPY app app
COPY config config
COPY alembic.ini .
COPY migrations migrations
COPY scripts scripts

USER mingbao
EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
