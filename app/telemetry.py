import json
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
import logging
from pathlib import Path
from typing import Any

ALLOWED_FIELDS = {
    "level",
    "stage",
    "provider",
    "provider_kind",
    "model",
    "prompt_version",
    "schema",
    "attempt",
    "duration_ms",
    "latency_ms",
    "status",
    "error_kind",
    "error_type",
    "retryable",
    "cached",
    "fallback",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "breaker",
    "mode",
    "sources",
    "text_length",
    "rag_status",
}

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+)")


def _sanitize(val: Any) -> Any:
    if isinstance(val, str):
        return SECRET_RE.sub("[REDACTED]", val)
    if isinstance(val, dict):
        return {k: _sanitize(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize(v) for v in val]
    return val


class TelemetryLogger:
    def __init__(self, log_file: str) -> None:
        self.log_path = Path(log_file)
        if self.log_path.parent:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._handler = RotatingFileHandler(
            self.log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )

    def log(
        self,
        request_id: str,
        layer: str,
        event: str,
        **fields: Any,
    ) -> None:
        safe_fields = {
            k: _sanitize(v)
            for k, v in fields.items()
            if k in ALLOWED_FIELDS
        }
        level = safe_fields.pop("level", "INFO")
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "request_id": _sanitize(request_id),
            "layer": layer,
            "stage": safe_fields.pop("stage", layer),
            "event": event,
            **safe_fields,
        }
        record = logging.LogRecord(
            name="coach",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg=json.dumps(entry, ensure_ascii=False),
            args=(),
            exc_info=None,
        )
        self._handler.emit(record)
        self._handler.flush()
