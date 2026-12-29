# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip build \
 && python -m build --wheel --outdir /dist

FROM python:3.12-slim
LABEL org.opencontainers.image.title="prior-auth-data-platform" \
      org.opencontainers.image.description="Prior authorization metrics and a governed MCP server (synthetic data only)" \
      org.opencontainers.image.licenses="MIT"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PA_LOG_FORMAT=json
WORKDIR /app
COPY --from=build /dist/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl && rm /tmp/*.whl \
 && useradd --create-home --uid 10001 priorauth \
 && mkdir -p /app/data /app/artifacts && chown -R priorauth /app
COPY --chown=priorauth config ./config
COPY --chown=priorauth dbt ./dbt
USER priorauth
EXPOSE 8000
VOLUME ["/app/data", "/app/artifacts"]
ENTRYPOINT ["priorauth"]
CMD ["run"]
