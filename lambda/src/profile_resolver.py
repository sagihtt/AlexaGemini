"""Resolução da identidade do falante via Alexa Voice ID ou perfil da conta."""

from __future__ import annotations

import logging
from typing import Any

from src.config import AppConfig
from src.models import SpeakerIdentity
from src.persona import sanitize_person_id, sanitize_user_name

logger = logging.getLogger("alexa_gemini.profile")

ACCOUNT_NAME_SESSION_KEY = "account_given_name"


def _extract_person_id(handler_input: Any) -> str | None:
    envelope = getattr(handler_input, "request_envelope", None)
    context = getattr(envelope, "context", None)
    system = getattr(context, "system", None)
    person = getattr(system, "person", None)
    if person is None:
        return None
    raw_id = getattr(person, "person_id", None) or getattr(person, "personId", None)
    return sanitize_person_id(raw_id)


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


def resolve_speaker(
    handler_input: Any,
    config: AppConfig,
    session_attributes: dict[str, Any],
) -> SpeakerIdentity:
    """Identifica quem fala via Voice ID ao vivo ou nome da conta em cache."""
    person_id = _extract_person_id(handler_input)
    if person_id:
        return SpeakerIdentity(person_id=person_id)

    if ACCOUNT_NAME_SESSION_KEY in session_attributes:
        cached = sanitize_user_name(session_attributes.get(ACCOUNT_NAME_SESSION_KEY))
        return SpeakerIdentity(display_name=cached)

    resolved: str | None = None
    if config.use_alexa_profile_name:
        ups_client = _get_ups_client(handler_input)
        if ups_client is not None and hasattr(ups_client, "get_profile_given_name"):
            try:
                resolved = sanitize_user_name(ups_client.get_profile_given_name())
            except Exception as exc:
                logger.debug("Não foi possível ler profile given name: %s", exc)

    if not resolved:
        resolved = sanitize_user_name(config.user_name)

    session_attributes[ACCOUNT_NAME_SESSION_KEY] = resolved or ""
    return SpeakerIdentity(display_name=resolved)
