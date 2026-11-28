# AFI platform image (api, worker and voice). Build from the repo root:
#   docker build -f platform/Dockerfile -t afi-platform:dev .
# Layout inside the image mirrors the repo: /srv/platform (code), /srv/data/rassed/rules (rules baked in),
# /srv/eval. AFI's confidential raw/clean files are never baked in; the load service mounts them at run time.
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/platform

# OCR engine with its Arabic and French data and the PDF page tools, installed at build time from the
# distribution pinned by the base digest; nothing is downloaded at run time. libfribidi0 and the two fonts let
# the test suite render its fictitious scans; tini is PID 1 so processes killed after an OCR timeout are reaped.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ara tesseract-ocr-fra poppler-utils libfribidi0 fonts-dejavu-core fonts-hosny-amiri tini \
 && rm -rf /var/lib/apt/lists/*

COPY platform/pyproject.toml ./
COPY platform/conftest.py ./conftest.py
COPY platform/app ./app
COPY platform/kernel ./kernel
COPY platform/modules ./modules
COPY platform/scripts ./scripts
# editable install keeps kernel.config.REPO_ROOT = /srv
RUN pip install -e .

# rule catalogue: code-like configuration interpreted by proc_rules, versioned and tested with it
COPY data/rassed/rules /srv/data/rassed/rules
# eval sets are invented test material, not data of AFI
COPY eval /srv/eval

# HermiT (dalila_ontology) runs on Java, only inside this image
RUN apt-get update && apt-get install -y --no-install-recommends default-jre-headless && rm -rf /var/lib/apt/lists/*

# run-time user owns nothing: the code stays read-only for it (no chown)
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin afi
USER 10001

EXPOSE 8000 8001
HEALTHCHECK --interval=15s --timeout=10s --start-period=30s --retries=5 CMD ["python","-m","app.healthcheck","api"]
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
