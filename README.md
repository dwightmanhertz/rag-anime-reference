# RAG (Retrieval Augmented Generation) Anime Reference API

A Flask-based RAG application with OpenTelemetry tracing, ChromaDB for vector storage, and Grafana Tempo for distributed tracing.

## Architecture Overview

The application follows a **decoupled architecture** where traces are automatically exported via OpenTelemetry to the collector, which then forwards them to Grafana Tempo.

```mermaid
graph TD
    subgraph Services["Services"]
        Flask[Flask RAG App<br/>Port: 5000]
        ChromaDB[ChromaDB<br/>v1.5.9, Port: 8000]
        Redis[Redis<br/>Port: 6379]
    end

    subgraph Observability["Observability Stack"]
        OTelCollector[OpenTelemetry Collector<br/>Ports: 4317/4318]
        Tempo[Grafana Tempo<br/>Port: 9090]
    end

    Flask -->|HTTP API| ChromaDB
    ChromaDB -.->|Vector Queries| Flask
    
    subgraph Network["Network"]
        OTelCollector -->|OTLP Export| Tempo
    end

    Flask -.->|OTLP Traces| OTelCollector
    
    subgraph Network["Network"]
        OTelCollector -->|OTLP Export| Tempo
    end

    Flask -.->|OTLP Traces| OTelCollector
    
    style Services fill:#e1f5ff
    style Observability fill:#fff4e6
    style Network fill:#f0f0f0
```

### Key Architecture Points:

1. **Flask RAG App** (Port 5000): Main API server with OpenTelemetry instrumentation
2. **ChromaDB** (Port 8000): Vector database for storing anime embeddings
3. **Redis** (Port 6379, optional): Caching layer for performance
4. **OpenTelemetry Collector** (Ports 4317/4318): Collects traces from Flask app and forwards to Tempo
5. **Grafana Tempo** (Port 9090): Distributed tracing backend that receives traces via OTLP collector

### Important: Decoupled Trace Export

**The Flask app does NOT directly connect to Tempo.** Instead:
- OpenTelemetry automatically exports traces via OTLP (port 4317/4318) to the OpenTelemetry Collector
- The OpenTelemetry Collector then forwards traces to Tempo via OTLP protocol (port 9095)
- This decoupling allows you to run Tempo independently or use other observability backends

## Services Overview

| Service | Port | Description |
|---------|------|-------------|
| Flask RAG App | 5000 | Main API server with OpenTelemetry instrumentation |
| ChromaDB (v1.5.9) | 8000 | Vector database for storing anime embeddings |
| Grafana Tempo | 9090 | Distributed tracing backend (receives traces via OTLP collector) |
| OpenTelemetry Collector | 4317/4318 | Collects traces from Flask app and forwards to Tempo via OTLP protocol |
| Redis (optional) | 6379 | Caching layer for performance |

**Note on Observability**: The Flask app does NOT directly connect to Tempo. Instead, OpenTelemetry automatically exports traces via OTLP (port 4317/4318) to the OpenTelemetry Collector, which then forwards them to Tempo.

## Quick Start

### Prerequisites

- Docker and Docker Compose installed
- Python 3.10+ (for local development)

### Running with Docker Compose

```bash
# Start all services (Flask app, ChromaDB, Tempo, OpenTelemetry Collector)
docker-compose up --build

# Access the API at http://localhost:5001
```

### Environment Variables


### API Endpoints

#### Health Check
```bash
curl http://localhost:5000/health
```


## API Response Examples

### Health Check Response
```json
{
  "status": "healthy",
  "timestamp": "2024-01-01T00:00:00.000Z",
  "services": {
    "chromadb": {
      "status": "connected",
      "collections": 5
    },
    "tempo": {
      "status": "decoupled",
      "export_method": "OTLP to OpenTelemetry Collector"
    }
  }
}
```


## Development

### Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Run the Flask app locally
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
python app/app.py
```


### Model Source
https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF?utm_source=chatgpt.com


### View Traces in Tempo

1. Open Tempo UI at http://localhost:9090
2. Click on "Traces" in the left sidebar
3. Select your service (anime-reference) from the dropdown
4. Click on a trace to see the span tree and details


## License

MIT License - see LICENSE file for details.
