# AFI platform image (api and worker). Build from the repo root:
#   docker build -f platform/Dockerfile -t afi-platform .
# Layout inside the image mirrors the repo: /srv/platform (code), /srv/data/rassed (rules baked in;
# AFI's confidential raw/clean files are never baked in, they are mounted at runtime).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/platform

COPY platform/pyproject.toml ./
COPY platform/app ./app
COPY platform/kernel ./kernel
COPY platform/modules ./modules
COPY platform/scripts ./scripts
# editable install keeps kernel.config.REPO_ROOT = /srv
RUN pip install -e .

COPY data/rassed/rules /srv/data/rassed/rules
# eval sets are invented test material, not data of AFI
COPY eval /srv/eval

RUN useradd --create-home afi && chown -R afi /srv
USER afi

EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
