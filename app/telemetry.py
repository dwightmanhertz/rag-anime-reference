
import os
import logging
import atexit

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource

# Tracing
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter,
)

# Logging
from opentelemetry._logs import set_logger_provider
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import (
    OTLPLogExporter,
)


# -------------------------
# Shared resource
# -------------------------

resource = Resource.create({
    "service.name": "anime-reference",
})


# -------------------------
# Collector configuration
# -------------------------

collector_endpoint = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "http://otel-collector:4317",
)

# gRPC exporters expect host:port
collector_endpoint = (
    collector_endpoint
    .removeprefix("http://")
    .removeprefix("https://")
)


# -------------------------
# Tracing configuration
# -------------------------

provider = TracerProvider(resource=resource)

trace_exporter = OTLPSpanExporter(
    endpoint=collector_endpoint,
    insecure=True,
    timeout=5,
)

provider.add_span_processor(
    BatchSpanProcessor(trace_exporter)
)

trace.set_tracer_provider(provider)

tracer = trace.get_tracer(__name__)


# -------------------------
# Logging configuration
# -------------------------

logger_provider = LoggerProvider(resource=resource)

log_exporter = OTLPLogExporter(
    endpoint=collector_endpoint,
    insecure=True,
    timeout=5,
)

logger_provider.add_log_record_processor(
    BatchLogRecordProcessor(
        log_exporter,
        export_timeout_millis=5000,
    )
)

set_logger_provider(logger_provider)

# Bridge standard Python logging to OpenTelemetry
otel_logging_handler = LoggingHandler(
    level=logging.NOTSET,
    logger_provider=logger_provider,
)

# Register handler on the root logger
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)

existing_otel_handler = next(
    (
        handler
        for handler in root_logger.handlers
        if isinstance(handler, LoggingHandler)
    ),
    None,
)

if existing_otel_handler is None:
    root_logger.addHandler(otel_logging_handler)
else:
    otel_logging_handler = existing_otel_handler


# -------------------------
# Graceful shutdown
# -------------------------

def shutdown_telemetry():
    try:
        logger_provider.force_flush(timeout_millis=5000)
    except Exception:
        pass

    try:
        logger_provider.shutdown()
    except Exception:
        pass

    try:
        provider.force_flush(timeout_millis=5000)
    except Exception:
        pass

    try:
        provider.shutdown()
    except Exception:
        pass


atexit.register(shutdown_telemetry)
