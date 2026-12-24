# ────────────────────────────────────────────────────────────────
# BidKaro — Backend Production Dockerfile (Root Context)
# Python 3.12 Slim with optimized C extensions & FastEmbed ONNX
# ────────────────────────────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

# System deps: PostgreSQL client, build tools, curl for health checks, and Tesseract with the language files that read
# scanned and scrambled tender pages in Indian languages (app/services/page_reader.py)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc g++ build-essential curl \
    tesseract-ocr tesseract-ocr-osd tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-mar tesseract-ocr-guj \
    tesseract-ocr-tam tesseract-ocr-tel tesseract-ocr-kan tesseract-ocr-mal tesseract-ocr-ben tesseract-ocr-pan \
    tesseract-ocr-ori tesseract-ocr-asm \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps in isolated cache layer
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Pre-cache FastEmbed ONNX model so startup is instant (0ms download). The runtime reads the same path
# via FASTEMBED_CACHE_PATH (app/services/embeddings.py); without it every boot re-downloaded the model.
ENV FASTEMBED_CACHE_PATH=/app/.fastembed_cache
RUN python -c "import os; from fastembed import TextEmbedding; TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir=os.environ['FASTEMBED_CACHE_PATH'])"

# Copy backend application source
COPY backend/ .

# Set PYTHONPATH explicitly inside container
ENV PYTHONPATH=/app

# Pre-create upload directory
RUN mkdir -p /app/uploads

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
