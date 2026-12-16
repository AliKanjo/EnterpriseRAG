# Deployment

The application is one Docker image: the React build and the FastAPI API in one process
(`uvicorn app.web:app`), the API under `/api` and the website everywhere else. The embedding and
reranking models are downloaded into the image at build time, so the container needs internet access
only for the Groq API.

For a free public demo with the sample documents, see `docs/huggingface.md` (Hugging Face Spaces).

## With Docker Compose (recommended)

1. Copy `backend/.env.example` to `backend/.env` and set at least `GROQ_API_KEY`, `GROQ_MODEL` and
   `JWT_SECRET` (32+ characters; the example file shows how to generate one). The database and Qdrant
   addresses in that file are replaced by the Compose file, so they can stay as they are.
2. Create a `.env` file next to `docker-compose.yml` with a strong database password:

   ```
   POSTGRES_PASSWORD=change-me-to-a-long-random-value
   ```

   Set it before the first start: PostgreSQL keeps the password it was created with.
3. Build and start everything:

   ```bash
   docker compose --profile app up -d --build
   ```

4. Create the first administrator (it asks for the password) and, if wanted, load the sample documents:

   ```bash
   docker compose exec app python -m app.database.create_admin --email admin@example.com --name "Admin"
   docker compose exec app python -m app.ingestion.seed_samples
   ```

5. Open http://SERVER:8000.

Database migrations run automatically each time the app container starts.
`docker compose ps` shows the app as `healthy` once `/api/health` answers.

## One container, no separate databases

For a small installation the image can keep everything in one volume, with SQLite and Qdrant's
local folder mode:

```bash
docker volume create rag_data
docker run --rm -v rag_data:/data --env-file backend/.env \
  -e DATABASE_URL=sqlite:////data/rag.db -e QDRANT_URL=/data/qdrant \
  enterprise-rag sh -c "alembic upgrade head && python -m app.ingestion.seed_samples"
docker run -d --name enterprise-rag -p 8000:8000 -v rag_data:/data --env-file backend/.env \
  -e DATABASE_URL=sqlite:////data/rag.db -e QDRANT_URL=/data/qdrant enterprise-rag
```

The Qdrant folder can be used by one process at a time, so run `seed_samples` (as above) while the app
container is stopped. Documents uploaded through the website need no such step.

## HTTPS

The container serves plain HTTP on port 8000. Put it behind a reverse proxy that terminates HTTPS
(for example Caddy, nginx or a cloud load balancer) and forward all paths to port 8000. The app is
started with `--proxy-headers`, so it sees the original client address. Do not expose port 8000
directly to the internet: login tokens must only travel over HTTPS.

## Data and backups

- PostgreSQL: `./postgres_data` (users, documents, permissions, conversations, audit log).
- Qdrant: `./qdrant_storage` (the search index; it can be rebuilt with "Re-index" in the website).
- Uploaded files: the `app_data` volume (`/data/uploads` in the container).

Back up PostgreSQL (`docker compose exec postgres pg_dump -U rag enterprise_rag > backup.sql`) and the
uploaded files. The PostgreSQL and Qdrant ports are published on 127.0.0.1 only.

## Updating

```bash
git pull
docker compose --profile app up -d --build
```

Migrations run on start. If the embedding model is changed, re-index every document, because vectors
from different models cannot be compared.

## Groq limits

Every question uses up to about five model calls (query rewriting, evidence check, answer, claim
verification, and retries). Short rate-limit waits are retried automatically; a longer limit (for
example the daily token limit of a free account) returns a clear "rate limit reached" message to the
user. For many users, choose a paid Groq tier or a smaller model in `GROQ_MODEL`.

## Building behind a company proxy

If the network inspects TLS traffic, pass the company's CA certificate to the build. It is used to
download packages and models and is not kept in the image:

```bash
docker build --secret id=extra_ca,src=company-ca.crt -t enterprise-rag .
```

The image uses CPU-only PyTorch (`TORCH_INDEX` build argument); the models are small and run well on CPU.
