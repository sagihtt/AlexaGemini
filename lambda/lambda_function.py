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
from src.config import VALID_VOICE_NAMES, AppConfig
from src.conversation import ConversationManager
from src.exceptions import ConfigError
from src.gemini_client import GeminiClient
from src.google_tts import GoogleTtsSynthesizer
from src.handlers import build_skill
from src.memory_store import UserMemoryStore
from src.observability import configure_logging
from src.speech_formatter import format_plain_for_speech

configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger("alexa_gemini.entrypoint")


class _MisconfiguredSkillHandler(AbstractRequestHandler):
    """Responde por voz caso a chave da API ou configuração inicial esteja inválida."""

    def __init__(self, reason: str, voice_name: str = "") -> None:
        self._reason = reason
        self._voice_name = voice_name if voice_name in VALID_VOICE_NAMES else ""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return True

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.error("Skill executada com configuração inválida: %s", self._reason)
        speech = format_plain_for_speech(
            "A chave da API do Gemini ainda não foi configurada corretamente. "
            "Revise as variáveis de ambiente ou o arquivo de segredos.",
            voice_name=self._voice_name,
        )
        return (
            handler_input.response_builder
            .speak(speech)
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
        tts_synthesizer = GoogleTtsSynthesizer(config=config) if config.google_tts_enabled else None
        memory_store = UserMemoryStore(config=config) if config.enable_persistent_memory else None
        service = AssistantService(
            config=config,
            gemini_client=gemini_client,
            conversation=conversation,
            tts_synthesizer=tts_synthesizer,
            memory_store=memory_store,
        )
        return build_skill(service=service, config=config).lambda_handler()
    except ConfigError as exc:
        logger.error("Falha de configuração ao iniciar skill: %s", exc)
        raw_voice = os.environ.get("ALEXA_VOICE_NAME", "").strip()
        fallback_sb = SkillBuilder()
        fallback_sb.add_request_handler(
            _MisconfiguredSkillHandler(str(exc), voice_name=raw_voice)
        )
        return fallback_sb.lambda_handler()


_CACHED_HANDLER: Any | None = None


def reset_cached_handler() -> None:
    """Limpa o handler em cache para permitir testes isolados de inicialização."""
    global _CACHED_HANDLER
    _CACHED_HANDLER = None


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Handler principal invocado pela infraestrutura da Alexa."""
    global _CACHED_HANDLER
    if _CACHED_HANDLER is None:
        _CACHED_HANDLER = _create_lambda_handler()
    return _CACHED_HANDLER(event, context)
