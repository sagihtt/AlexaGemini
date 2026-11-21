"""Envio opcional de resposta progressiva via Alexa Directive Service."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("alexa_gemini.progressive")


def send_progressive_response(handler_input: Any, speech_text: str = "Só um instante.") -> None:
    """Envia fala preliminar sem interromper o fluxo principal em caso de falha."""
    try:
        from ask_sdk_model.services.directive import (
            Header,
            SendDirectiveRequest,
            SpeakDirective,
        )

        request_id = handler_input.request_envelope.request.request_id
        directive_service = handler_input.service_client_factory.get_directive_service()
        directive_request = SendDirectiveRequest(
            header=Header(request_id=request_id),
            directive=SpeakDirective(speech=speech_text),
        )
        directive_service.enqueue(directive_request)
    except Exception as exc:
        logger.debug("Progressive response ignorado: %s", exc)
