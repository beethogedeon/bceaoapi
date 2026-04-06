FROM python:3.12-slim

WORKDIR /app

# Install system dependencies for psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY pyproject.toml README.md ./
COPY bceaoapi/ ./bceaoapi/
RUN pip install --no-cache-dir ".[api]" psycopg2-binary

# Copy API source
COPY api/ ./api/

# Railway injects PORT; default to 8000 for local use
ENV PORT=8000

EXPOSE $PORT

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port $PORT"]
