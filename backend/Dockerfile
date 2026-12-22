# The API image. Runs locally under docker compose, and on Render as a Docker web service.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/models

WORKDIR /app

# Copy requirements first: this layer is only rebuilt when dependencies change,
# not on every code edit.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Download the embedding model now, while building, so it's part of the image. Free hosts
# wipe their disk on every restart; without this the server would re-download ~130 MB each
# time it wakes up. (Keep the model name in step with EMBEDDING_MODEL in app/config.py.)
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

COPY app ./app

# Don't run as root inside the container.
RUN useradd --create-home appuser \
    && mkdir -p /data/uploads \
    && chown -R appuser /data /models
USER appuser

ENV UPLOAD_DIR=/data/uploads PORT=8000
EXPOSE 8000
# Render tells the app which port to use through $PORT (locally it's 8000).
# --proxy-headers: behind Render's proxy, read the visitor's real address (used for the login
# limits) from the X-Forwarded-For header instead of seeing only the proxy's address.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'"]
