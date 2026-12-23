"""Structured logging: readable locally, JSON in production."""

from __future__ import annotations

import logging

import structlog


def configure_logging(*, as_json: bool) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # httpx logs full URLs, which can include what a user typed.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    renderer = structlog.processors.JSONRenderer() if as_json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    )
