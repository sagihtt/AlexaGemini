"""Ponto de entrada da AWS Lambda / Alexa-Hosted Skill."""

from __future__ import annotations

import logging
import os
from typing import Any

from ask_sdk_core.dispatch_components import AbstractRequestHandler
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_model import Response

from src.assistant_service import AssistantService
from src.config import AppConfig
from src.conversation import ConversationManager
from src.exceptions import ConfigError
from src.gemini_client import GeminiClient
from src.handlers import build_skill
from src.observability import configure_logging

configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger("alexa_gemini.entrypoint")


class _MisconfiguredSkillHandler(AbstractRequestHandler):
    """Responde por voz caso a chave da API ou configuração inicial esteja inválida."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return True

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.error("Skill executada com configuração inválida: %s", self._reason)
        return (
            handler_input.response_builder
            .speak(
                "A chave da API do Gemini ainda não foi configurada corretamente. "
                "Revise as variáveis de ambiente ou o arquivo de segredos."
            )
            .set_should_end_session(True)
            .response
        )


def _create_lambda_handler() -> Any:
    try:
        config = AppConfig.from_env()
        configure_logging(config.log_level)
        gemini_client = GeminiClient(config=config)
        conversation = ConversationManager(
            max_turns=config.max_history_turns,
            max_session_bytes=config.max_session_bytes,
        )
        service = AssistantService(
            config=config,
            gemini_client=gemini_client,
            conversation=conversation,
        )
        return build_skill(service=service, config=config).lambda_handler()
    except ConfigError as exc:
        logger.error("Falha de configuração ao iniciar skill: %s", exc)
        fallback_sb = SkillBuilder()
        fallback_sb.add_request_handler(_MisconfiguredSkillHandler(str(exc)))
        return fallback_sb.lambda_handler()


_CACHED_HANDLER: Any | None = None


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Handler principal invocado pela infraestrutura da Alexa."""
    global _CACHED_HANDLER
    if _CACHED_HANDLER is None:
        _CACHED_HANDLER = _create_lambda_handler()
    return _CACHED_HANDLER(event, context)
