# The `vision` command with the base dependencies only. Add a pipeline with a derived image:
# examples/flat-boxes/Dockerfile shows how, and docs/standalone.md explains it.
FROM python:3.12-slim AS build
# The same uv as .github/workflows/ci.yml.
RUN pip install --no-cache-dir uv==0.13.7
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /src
# The example's pyproject.toml is part of the uv workspace, so the lock check needs it. The example
# itself is not installed.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY examples/flat-boxes/pyproject.toml examples/flat-boxes/
COPY src src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim
RUN useradd --create-home --uid 1000 vision
COPY --from=build /opt/venv /opt/venv
# PIP_PYTHON makes `pip install` in a derived image install into this environment.
ENV PATH=/opt/venv/bin:$PATH \
    PIP_PYTHON=/opt/venv/bin/python \
    PYTHONUNBUFFERED=1
WORKDIR /work
USER vision
ENTRYPOINT ["vision"]
CMD ["--help"]
