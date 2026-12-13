# The whole application in one image: React build + FastAPI API (+ the two local AI models).
#
#   docker compose --profile app up -d --build
#
# Behind a TLS-inspecting company proxy, pass its CA certificate for the build only:
#   docker build --secret id=extra_ca,src=company-ca.crt .
# It is used to download packages and models and is not kept in the image.

FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=secret,id=extra_ca,required=false \
    set -e; \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/models
WORKDIR /app/backend

# CPU-only PyTorch keeps the image about 2 GB smaller; the models are small and run fine on CPU.
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt ./
RUN --mount=type=secret,id=extra_ca,required=false \
    set -e; \
    if [ -s /run/secrets/extra_ca ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/ca.pem; \
      export PIP_CERT=/tmp/ca.pem; \
    fi; \
    pip install torch --index-url "$TORCH_INDEX" && pip install -r requirements.txt; \
    rm -f /tmp/ca.pem

# Download the embedding and reranking models now, so the container starts without internet access.
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
ARG RERANKER_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2
RUN --mount=type=secret,id=extra_ca,required=false \
    set -e; \
    if [ -s /run/secrets/extra_ca ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/ca.pem; \
      export REQUESTS_CA_BUNDLE=/tmp/ca.pem SSL_CERT_FILE=/tmp/ca.pem; \
    fi; \
    python -c "from sentence_transformers import CrossEncoder, SentenceTransformer; \
SentenceTransformer('$EMBEDDING_MODEL'); CrossEncoder('$RERANKER_MODEL')"; \
    rm -f /tmp/ca.pem

COPY backend/ ./
COPY data/ /app/data/
COPY --from=frontend /src/frontend/dist /app/frontend/dist

# /data holds everything the app writes: uploads, and the SQLite file and search folder when no
# separate database or Qdrant server is used. Mount a volume there to keep it.
RUN useradd --create-home --uid 1000 rag && mkdir -p /data/uploads && chown -R rag /data
USER rag
ENV ENVIRONMENT=production UPLOAD_DIR=/data/uploads HF_HUB_OFFLINE=1 \
    EMBEDDING_MODEL=$EMBEDDING_MODEL RERANKER_MODEL=$RERANKER_MODEL
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
# Files the app writes are private to its user (some container runtimes start with umask 0000).
# Apply database migrations, then serve the website and the API on port 8000.
CMD ["sh", "-c", "umask 027 && alembic upgrade head && exec uvicorn app.web:app --host 0.0.0.0 --port 8000 --proxy-headers"]
