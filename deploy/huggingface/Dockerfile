# syntax=docker/dockerfile:1
# Dockerfile for a Hugging Face Docker Space: a public demo of this project.
# Upload this file and README.md (next to it) to the Space; see docs/huggingface.md.
#
# The Space holds only these two files. The build downloads the project from GitHub, so a new
# commit on main reaches the Space with "Factory rebuild" (Space settings).
# The build steps follow ../../Dockerfile; keep the two in step.

FROM scratch AS source
ARG REPO=AliKanjo/EnterpriseRAG
ARG REF=main
# Docker looks up the latest commit of REF each build, so a new commit is never missed by the cache.
ADD https://github.com/${REPO}.git#${REF} /src


FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY --from=source /src/frontend/ ./
RUN npm ci --no-audit --no-fund && npm run build


FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/models
WORKDIR /app/backend

# CPU-only PyTorch: the basic Space has no GPU, and this keeps the image about 2 GB smaller.
COPY --from=source /src/backend/requirements.txt ./
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install torch --index-url "$TORCH_INDEX" && pip install -r requirements.txt

ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
ARG RERANKER_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2
RUN python -c "from sentence_transformers import CrossEncoder, SentenceTransformer; \
SentenceTransformer('$EMBEDDING_MODEL'); CrossEncoder('$RERANKER_MODEL')"

COPY --from=source /src/backend/ ./
COPY --from=source /src/data/ /app/data/
COPY --from=frontend /src/frontend/dist /app/frontend/dist

# Spaces run the container as user 1000. Everything the app writes goes to /data,
# which is wiped on every restart (the basic hardware has no lasting storage).
RUN useradd --create-home --uid 1000 rag && mkdir -p /data/uploads && chown -R rag /data
USER rag

# One process, no other servers: SQLite and a Qdrant folder, both in /data.
ENV ENVIRONMENT=production HF_HUB_OFFLINE=1 \
    EMBEDDING_MODEL=$EMBEDDING_MODEL RERANKER_MODEL=$RERANKER_MODEL \
    DATABASE_URL=sqlite:////data/rag.db QDRANT_URL=/data/qdrant UPLOAD_DIR=/data/uploads \
    FRAME_ANCESTORS=https://huggingface.co \
    QUESTIONS_PER_HOUR=20 \
    DEMO_EMAIL=employee@example.com DEMO_SHOW_LOGIN=true
# Secrets, added in the Space settings: GROQ_API_KEY, ADMIN_PASSWORD, DEMO_PASSWORD.
# Optional: JWT_SECRET (made up at each start when missing; logins end at a restart anyway)
# and the variable ADMIN_EMAIL (default admin@example.com).

EXPOSE 8000
CMD ["sh", "-c", "umask 027 && export JWT_SECRET=\"${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_urlsafe(48))')}\" && alembic upgrade head && python -m app.demo_setup && exec uvicorn app.web:app --host 0.0.0.0 --port 8000 --proxy-headers"]
