"""Resolução opcional do primeiro nome do usuário via perfil ou Voice ID da Alexa."""

from __future__ import annotations

import logging
from typing import Any

from src.config import AppConfig
from src.persona import sanitize_user_name

logger = logging.getLogger("alexa_gemini.profile")

USER_NAME_SESSION_KEY = "user_name"


def _get_ups_client(handler_input: Any) -> Any | None:
    factory = getattr(handler_input, "service_client_factory", None)
    if factory is None:
        return None
    getter = getattr(factory, "get_ups_service", None) or getattr(
        factory, "get_ups_service_client", None
    )
    if getter is None:
        return None
    try:
        return getter()
    except Exception as exc:
        logger.debug("UPS client indisponível: %s", exc)
        return None


def _has_recognized_person(handler_input: Any) -> bool:
    envelope = getattr(handler_input, "request_envelope", None)
    context = getattr(envelope, "context", None)
    system = getattr(context, "system", None)
    return getattr(system, "person", None) is not None


def resolve_user_name(
    handler_input: Any,
    config: AppConfig,
    session_attributes: dict[str, Any],
) -> str | None:
    """Obtém o primeiro nome na sessão, Voice ID/perfil Alexa ou configuração fixa."""
    if USER_NAME_SESSION_KEY in session_attributes:
        return sanitize_user_name(session_attributes.get(USER_NAME_SESSION_KEY))

    resolved: str | None = None

    if config.use_alexa_profile_name:
        ups_client = _get_ups_client(handler_input)
        if ups_client is not None:
            if _has_recognized_person(handler_input) and hasattr(
                ups_client, "get_person_profile_given_name"
            ):
                try:
                    resolved = sanitize_user_name(ups_client.get_person_profile_given_name())
                except Exception as exc:
                    logger.debug("Não foi possível ler person given name: %s", exc)

            if not resolved and hasattr(ups_client, "get_profile_given_name"):
                try:
                    resolved = sanitize_user_name(ups_client.get_profile_given_name())
                except Exception as exc:
                    logger.debug("Não foi possível ler profile given name: %s", exc)

    if not resolved:
        resolved = sanitize_user_name(config.user_name)

    session_attributes[USER_NAME_SESSION_KEY] = resolved or ""
    return resolved
