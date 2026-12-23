# The last stage, built by default, is the `vision` command with the base dependencies only. Add a
# pipeline with a derived image: examples/flat-boxes/Dockerfile shows how, and docs/standalone.md
# explains it. `--target app` builds the browser app with the examples instead: docs/app.md.
FROM python:3.12-slim AS build
# The same uv as .github/workflows/ci.yml.
RUN pip install --no-cache-dir uv==0.13.7
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /src
# The examples' pyproject.toml files are part of the uv workspace, so the lock check needs them. The
# examples themselves are not installed.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY examples/flat-boxes/pyproject.toml examples/flat-boxes/
COPY examples/tictactoe/pyproject.toml examples/tictactoe/
COPY src src
RUN uv sync --locked --no-dev --no-editable

# The app and the example pipelines, with their images. greentechhub-ui comes from git.
FROM build AS app-build
RUN apt-get update && apt-get install -y --no-install-recommends git
COPY examples/flat-boxes examples/flat-boxes
COPY examples/tictactoe examples/tictactoe
RUN uv sync --locked --no-dev --no-editable --all-packages --extra app

FROM python:3.12-slim AS app
# git fetches greentechhub-ui and uv installs, both for the app's own updates and new pipelines.
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.7
RUN useradd --create-home --uid 1000 vision && mkdir /data /shared && chown vision /data /shared
# Owned by the app's user, which installs pipelines into it.
COPY --from=app-build --chown=vision /opt/venv /opt/venv
COPY src/vision_workbench/app/launcher.py /opt/launcher.py
# For the launcher to copy into the shared folder, where their code can be edited.
COPY examples/flat-boxes /opt/examples/flat-boxes
COPY examples/tictactoe /opt/examples/tictactoe
ENV PATH=/opt/venv/bin:$PATH \
    PIP_PYTHON=/opt/venv/bin/python \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /work
USER vision
EXPOSE 8790
# A container is only reached through 0.0.0.0. The app has no login, so publish the port on the
# host's 127.0.0.1 only. Listening there, it lets nothing be saved. Arguments to `docker run` are
# added after these. compose.yaml turns saving on and, with the /data volume, updating.
ENTRYPOINT ["python", "-I", "/opt/launcher.py", "--host", "0.0.0.0", "--installed"]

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
