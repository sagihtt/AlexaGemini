"""Logging estruturado em JSON com mascaramento automático de segredos."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

_API_KEY_PATTERN = re.compile(r"(?:AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z._-]{20,})")
_SIGV4_PARAM_PATTERN = re.compile(
    r"(X-Amz-(?:Signature|Security-Token|Credential)=)[^&\s\"']+",
    flags=re.IGNORECASE,
)
_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/-]+=*", flags=re.IGNORECASE)
_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")

_STANDARD_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def redact_secrets(text: str) -> str:
    """Substitui chaves de API, JWTs e assinaturas S3 antes de registrar logs."""
    masked = _API_KEY_PATTERN.sub("[REDACTED_API_KEY]", text)
    masked = _SIGV4_PARAM_PATTERN.sub(r"\1[REDACTED_TOKEN]", masked)
    masked = _BEARER_PATTERN.sub(r"\1[REDACTED_TOKEN]", masked)
    return _JWT_PATTERN.sub("[REDACTED_TOKEN]", masked)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): _sanitize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_secrets(str(value))


class JsonLogFormatter(logging.Formatter):
    """Formata registros de log como JSON de linha única compatível com CloudWatch."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }

        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_ATTRS and not key.startswith("_"):
                payload[key] = _sanitize_value(value)

        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configura o logger raiz da aplicação com saída JSON estruturada."""
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)

    formatter = JsonLogFormatter()
    if root_logger.handlers:
        for handler in root_logger.handlers:
            handler.setFormatter(formatter)
    else:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root_logger.addHandler(stream_handler)

    return logging.getLogger("alexa_gemini")
