FROM scratch AS wheelhouse
FROM python:3.12.10-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH PYTHONPATH=/workspace DVC_NO_ANALYTICS=1
RUN apt-get update && apt-get install -y --no-install-recommends git nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 app && useradd -u 1000 -g app -m app
WORKDIR /workspace
COPY pyproject.toml uv.lock /opt/project/
RUN --mount=type=bind,from=wheelhouse,target=/wheelhouse \
    if [ -f /wheelhouse/requirements.txt ]; then \
        python -m venv /opt/venv \
        && /opt/venv/bin/pip install --no-index --find-links=/wheelhouse setuptools==80.9.0 wheel==0.45.1 \
        && /opt/venv/bin/pip install --no-index --no-build-isolation --require-hashes \
           --find-links=/wheelhouse -r /wheelhouse/requirements.txt; \
    else \
        pip install uv==0.13.14 \
        && uv sync --project /opt/project --locked --no-install-project --no-python-downloads; \
    fi \
    && mkdir /mlartifacts && chown app:app /mlartifacts
USER app
COPY --chown=app:app . /workspace
CMD ["uvicorn","src.api.main:app","--host","0.0.0.0","--port","8000","--workers","1"]
