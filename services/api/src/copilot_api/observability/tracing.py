"""OpenTelemetry tracing. Spans go to OTLP (e.g. Jaeger, Grafana Tempo, Honeycomb, LangSmith's OTel
endpoint) when OTEL_EXPORTER_OTLP_ENDPOINT is set, to the console when OTEL_CONSOLE=true, and are
always mirrored into the database (workflow_events, tool_executions, llm_calls) for the in-app trace view.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from ..guardrails.redaction import redact

_tracer = trace.get_tracer("ssquare.copilot")
memory_exporter: InMemorySpanExporter | None = None


def traces_url(endpoint: str) -> str:
    """OTEL_EXPORTER_OTLP_ENDPOINT is a base URL (OTel spec): append the signal path, as the SDK does when it
    reads the variable itself. A full .../v1/traces URL is accepted unchanged."""
    base = endpoint.rstrip("/")
    return base if base.endswith("/v1/traces") else base + "/v1/traces"


def configure_tracing(service_name: str, otlp_endpoint: str | None, console: bool, in_memory: bool = False,
                      headers: dict[str, str] | None = None) -> None:
    global memory_exporter
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url(otlp_endpoint),
                                                                        headers=headers)))
    if console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    if in_memory:
        memory_exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    trace.set_tracer_provider(provider)


def _attr(v: Any) -> Any:
    if isinstance(v, str | bool | int | float):
        return redact(v) if isinstance(v, str) else v
    return str(redact(v))[:500]


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None) -> Iterator[trace.Span]:
    tracer = trace.get_tracer("ssquare.copilot")
    with tracer.start_as_current_span(name) as sp:
        for k, v in (attributes or {}).items():
            if v is not None:
                sp.set_attribute(k, _attr(v))
        try:
            yield sp
        except Exception as e:
            sp.set_status(Status(StatusCode.ERROR, type(e).__name__))
            sp.record_exception(e)
            raise
