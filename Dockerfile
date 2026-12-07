# One-service image: React build + FastAPI + Chroma index
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ANONYMIZED_TELEMETRY=False

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY rag/ rag/
COPY ingest/ ingest/
COPY eval/questions.yaml eval/questions.yaml
COPY data/corpus.yaml data/corpus.yaml
COPY data/chunks/ data/chunks/
COPY --from=web /web/dist web/dist

# Rebuild the vector index and warm the local embedding model inside the image
# so Render's free (ephemeral) filesystem does not need to download on first ask.
RUN python ingest/embed_filings.py \
 && python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction; DefaultEmbeddingFunction()(['warmup'])"

EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
