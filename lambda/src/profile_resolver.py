"""Resolução da identidade do falante via Alexa Voice ID ou perfil da conta."""

from __future__ import annotations

import logging
import re
from typing import Any

from src.config import AppConfig
from src.models import SpeakerIdentity
from src.persona import sanitize_person_id, sanitize_user_name

logger = logging.getLogger("alexa_gemini.profile")

ACCOUNT_NAME_SESSION_KEY = "account_given_name"
LAST_LOGGED_PERSON_KEY = "last_logged_person_id"
_NOTE_SAFE_RE = re.compile(r"[^\w\sÀ-ÿ,.;:()'-]")


def _extract_person_id(handler_input: Any) -> str | None:
    envelope = getattr(handler_input, "request_envelope", None)
    context = getattr(envelope, "context", None)
    system = getattr(context, "system", None)
    person = getattr(system, "person", None)
    if person is None:
        return None
    raw_id = getattr(person, "person_id", None) or getattr(person, "personId", None)
    return sanitize_person_id(raw_id)


def _extract_user_id(handler_input: Any) -> str | None:
    envelope = getattr(handler_input, "request_envelope", None)
    session = getattr(envelope, "session", None)
    session_user = getattr(session, "user", None)
    raw_id = getattr(session_user, "user_id", None) or getattr(session_user, "userId", None)
    if not raw_id:
        context = getattr(envelope, "context", None)
        system = getattr(context, "system", None)
        sys_user = getattr(system, "user", None)
        raw_id = getattr(sys_user, "user_id", None) or getattr(sys_user, "userId", None)
    if isinstance(raw_id, str) and raw_id.strip():
        return raw_id.strip()[:256]
    return None


def _parse_mapped_profile(raw_profile: str | None) -> tuple[str | None, str | None]:
    if not raw_profile:
        return None, None
    if ":" in raw_profile:
        name_part, note_part = raw_profile.split(":", 1)
    else:
        name_part, note_part = raw_profile, ""
    display_name = sanitize_user_name(name_part)
    cleaned_note = " ".join(_NOTE_SAFE_RE.sub("", note_part).split()).strip()[:160]
    return display_name, (cleaned_note or None)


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
    user_id = _extract_user_id(handler_input)
    person_id = _extract_person_id(handler_input)
    if person_id:
        mapped_name, mapped_note = _parse_mapped_profile(
            config.get_person_profile_raw(person_id)
        )
        if session_attributes.get(LAST_LOGGED_PERSON_KEY) != person_id:
            session_attributes[LAST_LOGGED_PERSON_KEY] = person_id
            logger.info(
                "Falante reconhecido via Alexa Voice ID.",
                extra={"person_id": person_id, "mapped_profile": bool(mapped_name)},
            )
        return SpeakerIdentity(
            display_name=mapped_name,
            person_id=person_id,
            profile_note=mapped_note,
            user_id=user_id,
        )

    if ACCOUNT_NAME_SESSION_KEY in session_attributes:
        cached = sanitize_user_name(session_attributes.get(ACCOUNT_NAME_SESSION_KEY))
        return SpeakerIdentity(display_name=cached, user_id=user_id)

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
    return SpeakerIdentity(display_name=resolved, user_id=user_id)
