"""Adaptadores ASK SDK que conectam requisições Alexa ao AssistantService."""

from __future__ import annotations

import logging
import time

from ask_sdk_core.api_client import DefaultApiClient
from ask_sdk_core.dispatch_components import AbstractExceptionHandler, AbstractRequestHandler
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_core.skill_builder import CustomSkillBuilder, SkillBuilder
from ask_sdk_core.utils import is_intent_name, is_request_type
from ask_sdk_model import Response
from ask_sdk_model.ui import SimpleCard

from src.assistant_service import AssistantService
from src.config import AppConfig
from src.intent_parser import is_query_intent
from src.models import SkillReply, SpeakerIdentity
from src.persona import build_unexpected_error_reply
from src.profile_resolver import resolve_speaker
from src.progressive_response import send_progressive_response
from src.speech_formatter import format_plain_for_speech

logger = logging.getLogger("alexa_gemini.handlers")


def _render_reply(handler_input: HandlerInput, reply: SkillReply) -> Response:
    builder = handler_input.response_builder
    builder.speak(reply.speech).set_card(
        SimpleCard(title=reply.card_title, content=reply.card_content)
    )
    if reply.should_end_session:
        builder.set_should_end_session(True)
    elif reply.reprompt:
        builder.ask(reply.reprompt)
    return builder.response


def _get_speaker(handler_input: HandlerInput, config: AppConfig) -> SpeakerIdentity:
    session_attrs = handler_input.attributes_manager.session_attributes
    return resolve_speaker(handler_input, config, session_attrs)


class LaunchRequestHandler(AbstractRequestHandler):
    """Atende a abertura inicial da skill sem frase de consulta."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        speaker = _get_speaker(handler_input, self._config)
        return _render_reply(handler_input, self._service.handle_launch(speaker=speaker))


class AskGeminiIntentHandler(AbstractRequestHandler):
    """Encaminha qualquer intent de pergunta com slot `pergunta` ao Gemini."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        request = handler_input.request_envelope.request
        return (
            getattr(request, "object_type", None) == "IntentRequest"
            and is_query_intent(request.intent.name)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        started_at = time.monotonic()
        if self._config.enable_progressive_response:
            send_progressive_response(handler_input, voice_name=self._config.voice_name)

        intent = handler_input.request_envelope.request.intent
        slots = intent.slots or {}
        slot = slots.get("pergunta") or slots.get("frase")
        raw_value = slot.value if slot and slot.value else None
        session_obj = getattr(handler_input.request_envelope, "session", None)
        is_one_shot = bool(getattr(session_obj, "new", False))
        session_attrs = handler_input.attributes_manager.session_attributes
        speaker = resolve_speaker(handler_input, self._config, session_attrs)

        reply = self._service.handle_query(
            intent.name,
            raw_value,
            session_attrs,
            speaker=speaker,
            request_started_at=started_at,
            one_shot=is_one_shot,
        )
        return _render_reply(handler_input, reply)


class MemoryIntentHandler(AbstractRequestHandler):
    """Atende comandos dedicados de memória permanente (salvar, listar e apagar)."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_intent_name("LembrarFatoIntent")(handler_input)
            or is_intent_name("ConsultarMemoriaIntent")(handler_input)
            or is_intent_name("EsquecerMemoriaIntent")(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        intent = handler_input.request_envelope.request.intent
        session_obj = getattr(handler_input.request_envelope, "session", None)
        is_one_shot = bool(getattr(session_obj, "new", False))
        session_attrs = handler_input.attributes_manager.session_attributes
        speaker = resolve_speaker(handler_input, self._config, session_attrs)

        if intent.name == "LembrarFatoIntent":
            slots = intent.slots or {}
            slot = slots.get("pergunta")
            raw_fact = slot.value if slot and slot.value else None
            reply = self._service.handle_remember_fact(
                raw_fact,
                speaker=speaker,
                one_shot=is_one_shot,
            )
        elif intent.name == "ConsultarMemoriaIntent":
            reply = self._service.handle_list_facts(speaker=speaker, one_shot=is_one_shot)
        else:
            reply = self._service.handle_clear_facts(speaker=speaker, one_shot=is_one_shot)

        return _render_reply(handler_input, reply)


class ClearHistoryIntentHandler(AbstractRequestHandler):
    """Atende solicitações explícitas para reiniciar a conversa."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("LimparContextoIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        session_attrs = handler_input.attributes_manager.session_attributes
        speaker = resolve_speaker(handler_input, self._config, session_attrs)
        return _render_reply(
            handler_input,
            self._service.handle_clear_history(session_attrs, speaker=speaker),
        )


class RepeatIntentHandler(AbstractRequestHandler):
    """Repete a última resposta falada pelo assistente."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.RepeatIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        session_attrs = handler_input.attributes_manager.session_attributes
        speaker = resolve_speaker(handler_input, self._config, session_attrs)
        return _render_reply(
            handler_input,
            self._service.handle_repeat(session_attrs, speaker=speaker),
        )


class DevolverAlexaIntentHandler(AbstractRequestHandler):
    """Devolve o controle à Alexa quando o usuário pede para chamá-la de volta."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("DevolverAlexaIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        speaker = _get_speaker(handler_input, self._config)
        return _render_reply(
            handler_input,
            self._service.handle_handoff_to_alexa(speaker=speaker),
        )


class HelpIntentHandler(AbstractRequestHandler):
    """Fornece instruções rápidas de uso por voz."""

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return _render_reply(handler_input, self._service.handle_help())


class CancelOrStopIntentHandler(AbstractRequestHandler):
    """Encerra a sessão em comandos de parada ou cancelamento."""

    def __init__(self, service: AssistantService, config: AppConfig) -> None:
        self._service = service
        self._config = config

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_intent_name("AMAZON.CancelIntent")(handler_input)
            or is_intent_name("AMAZON.StopIntent")(handler_input)
            or is_intent_name("AMAZON.NavigateHomeIntent")(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        speaker = _get_speaker(handler_input, self._config)
        return _render_reply(handler_input, self._service.handle_stop(speaker=speaker))


class FallbackIntentHandler(AbstractRequestHandler):
    """Trata entradas de voz não reconhecidas pelo modelo de interação."""

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.FallbackIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return _render_reply(handler_input, self._service.handle_fallback())


class SessionEndedRequestHandler(AbstractRequestHandler):
    """Recebe notificações de encerramento automático da sessão."""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        request = handler_input.request_envelope.request
        reason = getattr(request, "reason", None)
        error = getattr(request, "error", None)
        if reason or error:
            logger.warning(
                "Sessão Alexa encerrada com motivo=%s erro=%s",
                reason,
                error,
            )
        return handler_input.response_builder.response


class GlobalExceptionHandler(AbstractExceptionHandler):
    """Captura exceções não previstas garantindo resposta amigável à Alexa."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def can_handle(self, handler_input: HandlerInput, exception: Exception) -> bool:
        return True

    def handle(self, handler_input: HandlerInput, exception: Exception) -> Response:
        logger.error("Exceção não tratada no handler Alexa: %s", exception, exc_info=True)
        speech = format_plain_for_speech(
            build_unexpected_error_reply(),
            voice_name=self._config.voice_name,
        )
        reprompt = format_plain_for_speech(
            "Pode repetir a pergunta?",
            voice_name=self._config.voice_name,
        )
        return (
            handler_input.response_builder
            .speak(speech)
            .ask(reprompt)
            .response
        )


def build_skill(service: AssistantService, config: AppConfig) -> SkillBuilder:
    """Registra handlers na ordem correta e retorna o builder configurado."""
    sb: SkillBuilder = CustomSkillBuilder(api_client=DefaultApiClient())
    if config.alexa_skill_id:
        sb.skill_id = config.alexa_skill_id
    sb.add_request_handler(LaunchRequestHandler(service, config))
    sb.add_request_handler(MemoryIntentHandler(service, config))
    sb.add_request_handler(AskGeminiIntentHandler(service, config))
    sb.add_request_handler(ClearHistoryIntentHandler(service, config))
    sb.add_request_handler(RepeatIntentHandler(service, config))
    sb.add_request_handler(DevolverAlexaIntentHandler(service, config))
    sb.add_request_handler(HelpIntentHandler(service))
    sb.add_request_handler(CancelOrStopIntentHandler(service, config))
    sb.add_request_handler(FallbackIntentHandler(service))
    sb.add_request_handler(SessionEndedRequestHandler())
    sb.add_exception_handler(GlobalExceptionHandler(config))
    return sb
