FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for embedding models
RUN apt-get update && apt-get install -y \
    gcc \
    libgomp1 \
    libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code and data
COPY app/ ./app/
COPY data/ ./data/

# Set environment variables for OpenTelemetry
ENV OTEL_SERVICE_NAME=anime-reference
ENV OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
ENV OTEL_TRACES_EXPORTER=otlp

# Set environment variables for ChromaDB and Phoenix
ENV CHROMA_HOST=chroma-db
ENV PHOENIX_HOST=phoenix

# Expose Flask port
EXPOSE 5000

# Run the application with OpenTelemetry auto-instrumentation
# --timeout 0 (no worker timeout): the collection load can embed 25k+ records
# for many minutes, which the default 30s gunicorn timeout would kill mid-way.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "0", "app.app:app"]
