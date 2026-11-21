"""Envio opcional de resposta progressiva via Alexa Directive Service."""

from __future__ import annotations

import logging
from typing import Any

from src.speech_formatter import format_plain_for_speech, wrap_ssml_speak

logger = logging.getLogger("alexa_gemini.progressive")


def build_progressive_ssml(
    speech_text: str = "Deixa eu ver aqui.",
    *,
    voice_name: str = "",
) -> str:
    """Monta payload SSML completo com tag raiz <speak> exigida pela Directive API."""
    body = format_plain_for_speech(speech_text, voice_name=voice_name)
    return wrap_ssml_speak(body)


def send_progressive_response(
    handler_input: Any,
    speech_text: str = "Deixa eu ver aqui.",
    *,
    voice_name: str = "",
) -> None:
    """Envia fala preliminar sem interromper o fluxo principal em caso de falha."""
    try:
        from ask_sdk_model.services.directive import (
            Header,
            SendDirectiveRequest,
            SpeakDirective,
        )

        request_id = handler_input.request_envelope.request.request_id
        directive_service = handler_input.service_client_factory.get_directive_service()
        ssml = build_progressive_ssml(speech_text, voice_name=voice_name)
        directive_request = SendDirectiveRequest(
            header=Header(request_id=request_id),
            directive=SpeakDirective(speech=ssml),
        )
        directive_service.enqueue(directive_request)
    except Exception as exc:
        logger.debug("Progressive response ignorado: %s", exc)
