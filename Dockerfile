FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY ontology_core ./ontology_core
COPY ontology_ingest ./ontology_ingest
COPY ontology_deploy ./ontology_deploy
COPY repos.yml ./

RUN pip install --no-cache-dir -e .

ENV PYTHONUNBUFFERED=1
ENV INGEST_CACHE_DIR=/data/ingest

EXPOSE 8765

ENTRYPOINT ["ontology-rag"]
CMD ["serve"]
