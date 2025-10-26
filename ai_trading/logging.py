from __future__ import annotations

import io
import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path
from typing import Any, Dict

import structlog

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

_stdout_file: io.TextIOBase | None = None
_stderr_file: io.TextIOBase | None = None
_stdout_tee: io.TextIOBase | None = None
_stderr_tee: io.TextIOBase | None = None


class _TeeStream(io.TextIOBase):
    def __init__(self, *streams: io.TextIOBase) -> None:
        self._streams = streams

    def write(self, data: str) -> int:  # type: ignore[override]
        for stream in self._streams:
            stream.write(data)
            stream.flush()
        return len(data)

    def flush(self) -> None:  # type: ignore[override]
        for stream in self._streams:
            stream.flush()

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return getattr(self._streams[0], "encoding", "utf-8")

    def isatty(self) -> bool:  # type: ignore[override]
        return any(getattr(stream, "isatty", lambda: False)() for stream in self._streams)

    def writable(self) -> bool:  # type: ignore[override]
        return True


def _setup_terminal_telem() -> None:
    global _stdout_file, _stderr_file, _stdout_tee, _stderr_tee
    if _stdout_tee is None:
        _stdout_file = open(LOG_DIR / "terminal.log", "a", encoding="utf-8")
        _stdout_tee = _TeeStream(sys.stdout, _stdout_file)
        sys.stdout = _stdout_tee  # type: ignore[assignment]
    if _stderr_tee is None:
        _stderr_file = open(LOG_DIR / "terminal.log", "a", encoding="utf-8")
        _stderr_tee = _TeeStream(sys.stderr, _stderr_file)
        sys.stderr = _stderr_tee  # type: ignore[assignment]


def configure_logging(level: int = logging.INFO) -> None:
    """Configure structured logging across services, streaming to stdout and rotating files."""
    _setup_terminal_telem()

    processors = [
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(level)

    file_handler = RotatingFileHandler(
        LOG_DIR / "app.log",
        maxBytes=5_000_000,
        backupCount=5,
    )
    file_handler.setLevel(level)

    error_handler = RotatingFileHandler(
        LOG_DIR / "error.log",
        maxBytes=2_000_000,
        backupCount=3,
    )
    error_handler.setLevel(logging.ERROR)

    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=[stream_handler, file_handler, error_handler],
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)


def bind_context(logger: structlog.stdlib.BoundLogger, **kwargs: Any) -> structlog.stdlib.BoundLogger:
    context: Dict[str, Any] = kwargs or {}
    return logger.bind(**context)
