"""Testes de execução para progressive_response, handlers, lambda_function e simulate_local."""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import tests  # noqa: F401
from simulate_local import _load_dotenv, _route_utterance
from src.config import AppConfig
from src.models import GeminiResponse
from src.progressive_response import build_progressive_ssml, send_progressive_response


def _install_fake_ask_sdk() -> dict[str, types.ModuleType]:
    """Cria dublês leves do ask_sdk_core e ask_sdk_model para rodar handlers localmente."""
    modules: dict[str, types.ModuleType] = {}

    class AbstractRequestHandler:
        pass

    class AbstractExceptionHandler:
        pass

    class ResponseBuilder:
        def __init__(self) -> None:
            self._data: dict[str, Any] = {}

        def speak(self, speech: str) -> ResponseBuilder:
            self._data["speech"] = speech
            return self

        def ask(self, reprompt: str) -> ResponseBuilder:
            self._data["reprompt"] = reprompt
            return self

        def set_card(self, card: Any) -> ResponseBuilder:
            self._data["card"] = card
            return self

        def set_should_end_session(self, flag: bool) -> ResponseBuilder:
            self._data["should_end_session"] = flag
            return self

        @property
        def response(self) -> dict[str, Any]:
            return dict(self._data)

    class SkillBuilder:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.request_handlers: list[Any] = []
            self.exception_handlers: list[Any] = []

        def add_request_handler(self, handler: Any) -> None:
            self.request_handlers.append(handler)

        def add_exception_handler(self, handler: Any) -> None:
            self.exception_handlers.append(handler)

        def lambda_handler(self) -> Any:
            def _invoke(handler_input: Any, _context: Any = None) -> dict[str, Any]:
                for h in self.request_handlers:
                    if h.can_handle(handler_input):
                        return h.handle(handler_input)
                raise RuntimeError("No handler matched")

            return _invoke

    class CustomSkillBuilder(SkillBuilder):
        pass

    class SimpleCard:
        def __init__(self, title: str = "", content: str = "") -> None:
            self.title = title
            self.content = content

    class Header:
        def __init__(self, request_id: str = "") -> None:
            self.request_id = request_id

    class SpeakDirective:
        def __init__(self, speech: str = "") -> None:
            self.speech = speech

    class SendDirectiveRequest:
        def __init__(self, header: Header, directive: SpeakDirective) -> None:
            self.header = header
            self.directive = directive

    def is_request_type(req_type: str) -> Any:
        return lambda hi: getattr(hi.request_envelope.request, "object_type", None) == req_type

    def is_intent_name(name: str) -> Any:
        return (
            lambda hi: getattr(hi.request_envelope.request, "object_type", None) == "IntentRequest"
            and getattr(getattr(hi.request_envelope.request, "intent", None), "name", None) == name
        )

    ask_sdk_core = types.ModuleType("ask_sdk_core")
    api_client = types.ModuleType("ask_sdk_core.api_client")
    api_client.DefaultApiClient = lambda: object()  # type: ignore[attr-defined]
    dispatch = types.ModuleType("ask_sdk_core.dispatch_components")
    dispatch.AbstractRequestHandler = AbstractRequestHandler  # type: ignore[attr-defined]
    dispatch.AbstractExceptionHandler = AbstractExceptionHandler  # type: ignore[attr-defined]
    hi_mod = types.ModuleType("ask_sdk_core.handler_input")
    hi_mod.HandlerInput = Any  # type: ignore[attr-defined]
    sb_mod = types.ModuleType("ask_sdk_core.skill_builder")
    sb_mod.SkillBuilder = SkillBuilder  # type: ignore[attr-defined]
    sb_mod.CustomSkillBuilder = CustomSkillBuilder  # type: ignore[attr-defined]
    utils_mod = types.ModuleType("ask_sdk_core.utils")
    utils_mod.is_request_type = is_request_type  # type: ignore[attr-defined]
    utils_mod.is_intent_name = is_intent_name  # type: ignore[attr-defined]

    ask_sdk_model = types.ModuleType("ask_sdk_model")
    ask_sdk_model.Response = dict  # type: ignore[attr-defined]
    ui_mod = types.ModuleType("ask_sdk_model.ui")
    ui_mod.SimpleCard = SimpleCard  # type: ignore[attr-defined]
    services_mod = types.ModuleType("ask_sdk_model.services")
    directive_mod = types.ModuleType("ask_sdk_model.services.directive")
    directive_mod.Header = Header  # type: ignore[attr-defined]
    directive_mod.SpeakDirective = SpeakDirective  # type: ignore[attr-defined]
    directive_mod.SendDirectiveRequest = SendDirectiveRequest  # type: ignore[attr-defined]

    modules.update(
        {
            "ask_sdk_core": ask_sdk_core,
            "ask_sdk_core.api_client": api_client,
            "ask_sdk_core.dispatch_components": dispatch,
            "ask_sdk_core.handler_input": hi_mod,
            "ask_sdk_core.skill_builder": sb_mod,
            "ask_sdk_core.utils": utils_mod,
            "ask_sdk_model": ask_sdk_model,
            "ask_sdk_model.ui": ui_mod,
            "ask_sdk_model.services": services_mod,
            "ask_sdk_model.services.directive": directive_mod,
            "_response_builder_cls": ResponseBuilder,  # type: ignore[dict-item]
        }
    )
    return modules


class AdaptersAndScriptsTest(unittest.TestCase):
    def test_build_and_send_progressive_response_wraps_in_speak_tag(self) -> None:
        ssml = build_progressive_ssml("Deixa eu ver aqui.", voice_name="Ricardo")
        self.assertEqual(ssml, '<speak><voice name="Ricardo">Deixa eu ver aqui.</voice></speak>')

        fake_modules = _install_fake_ask_sdk()
        enqueued: list[Any] = []
        directive_service = SimpleNamespace(enqueue=lambda req: enqueued.append(req))
        handler_input = SimpleNamespace(
            request_envelope=SimpleNamespace(request=SimpleNamespace(request_id="req-123")),
            service_client_factory=SimpleNamespace(get_directive_service=lambda: directive_service),
        )
        with patch.dict(sys.modules, fake_modules):
            send_progressive_response(handler_input, "Só um segundo.", voice_name="Ricardo")

        self.assertEqual(len(enqueued), 1)
        self.assertEqual(enqueued[0].header.request_id, "req-123")
        self.assertEqual(
            enqueued[0].directive.speech,
            '<speak><voice name="Ricardo">Só um segundo.</voice></speak>',
        )

    def test_handlers_and_lambda_entrypoint_with_fake_ask_sdk(self) -> None:
        fake_modules = _install_fake_ask_sdk()
        rb_cls = fake_modules.pop("_response_builder_cls")

        with patch.dict(sys.modules, fake_modules):
            import importlib

            import lambda_function
            from src import handlers
            from src.assistant_service import AssistantService
            from src.conversation import ConversationManager

            importlib.reload(handlers)
            importlib.reload(lambda_function)

            # 1. Testa fallback de configuração ausente falando com voz Ricardo
            lambda_function.reset_cached_handler()
            misconfigured_hi = SimpleNamespace(
                request_envelope=SimpleNamespace(
                    request=SimpleNamespace(object_type="LaunchRequest"),
                    context=SimpleNamespace(system=SimpleNamespace(person=None)),
                ),
                attributes_manager=SimpleNamespace(session_attributes={}),
                response_builder=rb_cls(),
            )
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
                lambda_function.reset_cached_handler()
                out = lambda_function.lambda_handler(misconfigured_hi, None)
            self.assertIn('<voice name="Ricardo">', out["speech"])
            self.assertTrue(out["should_end_session"])

            # 2. Testa dispatch de Launch, AskGemini e DevolverAlexa nos handlers
            cfg = AppConfig(
                api_key="AIzaTestKey12345678901234567890",
                enable_progressive_response=True,
            )
            stub_client = SimpleNamespace(
                generate_reply=lambda *a, **kw: GeminiResponse(
                    text="Motor usa eletromagnetismo.",
                    model_used="gemini-4-hydrogen",
                    latency_ms=200,
                )
            )
            service = AssistantService(
                config=cfg,
                gemini_client=stub_client,  # type: ignore[arg-type]
                conversation=ConversationManager(),
            )
            skill_fn = handlers.build_skill(service, cfg).lambda_handler()

            enqueued: list[Any] = []
            query_hi = SimpleNamespace(
                request_envelope=SimpleNamespace(
                    request=SimpleNamespace(
                        object_type="IntentRequest",
                        request_id="req-99",
                        intent=SimpleNamespace(
                            name="ExplicarIntent",
                            slots={"pergunta": SimpleNamespace(value="o motor")},
                        ),
                    ),
                    context=SimpleNamespace(
                        system=SimpleNamespace(
                            person=SimpleNamespace(person_id="amzn1.ask.person.USER1")
                        )
                    ),
                ),
                attributes_manager=SimpleNamespace(session_attributes={}),
                service_client_factory=SimpleNamespace(
                    get_directive_service=lambda: SimpleNamespace(
                        enqueue=lambda req: enqueued.append(req)
                    )
                ),
                response_builder=rb_cls(),
            )
            query_res = skill_fn(query_hi)
            self.assertEqual(len(enqueued), 1)
            self.assertIn("Motor usa eletromagnetismo.", query_res["speech"])

            handoff_hi = SimpleNamespace(
                request_envelope=SimpleNamespace(
                    request=SimpleNamespace(
                        object_type="IntentRequest",
                        intent=SimpleNamespace(name="DevolverAlexaIntent", slots={}),
                    ),
                    context=SimpleNamespace(
                        system=SimpleNamespace(
                            person=SimpleNamespace(person_id="amzn1.ask.person.USER1")
                        )
                    ),
                ),
                attributes_manager=SimpleNamespace(session_attributes={}),
                response_builder=rb_cls(),
            )
            handoff_res = skill_fn(handoff_hi)
            self.assertTrue(handoff_res["should_end_session"])
            self.assertIn('<alexa:name type="first" personId="amzn1.ask.person.USER1"/>', handoff_res["speech"])

    def test_simulate_local_routing_and_dotenv_loader(self) -> None:
        self.assertEqual(_route_utterance("como funciona o sol"), ("ComoIntent", "funciona o sol"))
        self.assertEqual(_route_utterance("me explica a gravidade"), ("ExplicarIntent", "a gravidade"))
        self.assertEqual(_route_utterance("pesquisa cotação do euro"), ("PesquisarIntent", "cotação do euro"))
        self.assertEqual(_route_utterance("frase livre qualquer"), ("PerguntarIntent", "frase livre qualquer"))

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('TEST_SIM_VAR="valor_teste"\n# comentario\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TEST_SIM_VAR", None)
                _load_dotenv(env_file)
                self.assertEqual(os.environ.get("TEST_SIM_VAR"), "valor_teste")
                os.environ.pop("TEST_SIM_VAR", None)


if __name__ == "__main__":
    unittest.main()
