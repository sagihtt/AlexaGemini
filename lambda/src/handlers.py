"""Adaptadores ASK SDK que conectam requisições Alexa ao AssistantService."""

from __future__ import annotations

import logging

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
from src.models import SkillReply
from src.progressive_response import send_progressive_response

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


class LaunchRequestHandler(AbstractRequestHandler):
    """Atende a abertura inicial da skill sem frase de consulta."""

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return _render_reply(handler_input, self._service.handle_launch())


class AskGeminiIntentHandler(AbstractRequestHandler):
    """Encaminha qualquer intent de pergunta com slot `pergunta` ao Gemini."""

    def __init__(self, service: AssistantService, *, enable_progressive: bool = False) -> None:
        self._service = service
        self._enable_progressive = enable_progressive

    def can_handle(self, handler_input: HandlerInput) -> bool:
        request = handler_input.request_envelope.request
        return (
            getattr(request, "object_type", None) == "IntentRequest"
            and is_query_intent(request.intent.name)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        if self._enable_progressive:
            send_progressive_response(handler_input)

        intent = handler_input.request_envelope.request.intent
        slots = intent.slots or {}
        slot = slots.get("pergunta")
        raw_value = slot.value if slot and slot.value else None
        session_attrs = handler_input.attributes_manager.session_attributes

        reply = self._service.handle_query(intent.name, raw_value, session_attrs)
        return _render_reply(handler_input, reply)


class ClearHistoryIntentHandler(AbstractRequestHandler):
    """Atende solicitações explícitas para reiniciar a conversa."""

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("LimparContextoIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        session_attrs = handler_input.attributes_manager.session_attributes
        return _render_reply(handler_input, self._service.handle_clear_history(session_attrs))


class RepeatIntentHandler(AbstractRequestHandler):
    """Repete a última resposta falada pelo assistente."""

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.RepeatIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        session_attrs = handler_input.attributes_manager.session_attributes
        return _render_reply(handler_input, self._service.handle_repeat(session_attrs))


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

    def __init__(self, service: AssistantService) -> None:
        self._service = service

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_intent_name("AMAZON.CancelIntent")(handler_input)
            or is_intent_name("AMAZON.StopIntent")(handler_input)
            or is_intent_name("AMAZON.NavigateHomeIntent")(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        return _render_reply(handler_input, self._service.handle_stop())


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
        return handler_input.response_builder.response


class GlobalExceptionHandler(AbstractExceptionHandler):
    """Captura exceções não previstas garantindo resposta amigável à Alexa."""

    def can_handle(self, handler_input: HandlerInput, exception: Exception) -> bool:
        return True

    def handle(self, handler_input: HandlerInput, exception: Exception) -> Response:
        logger.error("Exceção não tratada no handler Alexa: %s", exception, exc_info=True)
        return (
            handler_input.response_builder
            .speak("Tive um problema inesperado para processar isso. Pode tentar de novo?")
            .ask("Pode repetir a pergunta?")
            .response
        )


def build_skill(service: AssistantService, config: AppConfig) -> SkillBuilder:
    """Registra handlers na ordem correta e retorna o builder configurado."""
    sb: SkillBuilder = (
        CustomSkillBuilder(api_client=DefaultApiClient())
        if config.enable_progressive_response
        else SkillBuilder()
    )
    sb.add_request_handler(LaunchRequestHandler(service))
    sb.add_request_handler(
        AskGeminiIntentHandler(service, enable_progressive=config.enable_progressive_response)
    )
    sb.add_request_handler(ClearHistoryIntentHandler(service))
    sb.add_request_handler(RepeatIntentHandler(service))
    sb.add_request_handler(HelpIntentHandler(service))
    sb.add_request_handler(CancelOrStopIntentHandler(service))
    sb.add_request_handler(FallbackIntentHandler(service))
    sb.add_request_handler(SessionEndedRequestHandler())
    sb.add_exception_handler(GlobalExceptionHandler())
    return sb
