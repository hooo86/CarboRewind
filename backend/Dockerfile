# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
WORKDIR /src
# The exact versions of uv.lock (the ones the tests ran with), never "the latest": a new
# release of a dependency must not break the server at the next install.
RUN pip install --no-cache-dir "uv==0.11.32"
COPY pyproject.toml README.md uv.lock ./
RUN uv export --frozen --no-dev --no-emit-project --no-hashes -o requirements.txt \
    && pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt
COPY src ./src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /wheels .

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --system --uid 10001 --no-create-home carborewind
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels
WORKDIR /app
# Migrations are applied with: docker compose run --rm api alembic upgrade head
COPY alembic.ini ./
COPY migrations ./migrations
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
CMD ["uvicorn", "carborewind_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
