"""Typed integration with ssquare studio."""

from .api import SSquareAPIAdapter
from .base import SSquareAdapter
from .errors import AdapterError, Conflict, Forbidden, InvalidRequest, NotFound, Unavailable
from .mapping import DraftSlide, MappingReport, build_document, page_plan
from .mock import InMemoryProjectStore, MockSSquareAdapter
from .models import *  # noqa: F403

__all__ = [
    "SSquareAdapter", "MockSSquareAdapter", "SSquareAPIAdapter", "InMemoryProjectStore",
    "AdapterError", "Conflict", "Forbidden", "InvalidRequest", "NotFound", "Unavailable",
    "DraftSlide", "MappingReport", "build_document", "page_plan",
]
