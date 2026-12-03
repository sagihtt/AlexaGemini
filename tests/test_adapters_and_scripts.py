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

from simulate_local import _load_dotenv, _route_utterance, _ssml_to_plain_speech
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
            self.skill_id: str | None = None

        def add_request_handler(self, handler: Any) -> None:
            self.request_handlers.append(handler)

        def add_exception_handler(self, handler: Any) -> None:
            self.exception_handlers.append(handler)

        def lambda_handler(self) -> Any:
            def _invoke(handler_input: Any, _context: Any = None) -> dict[str, Any]:
                if self.skill_id:
                    app = getattr(
                        getattr(handler_input.request_envelope, "context", None),
                        "system",
                        None,
                    )
                    app_id = getattr(getattr(app, "application", None), "application_id", None)
                    if app_id != self.skill_id:
                        raise PermissionError("Skill ID mismatch")
                try:
                    for h in self.request_handlers:
                        if h.can_handle(handler_input):
                            return h.handle(handler_input)
                    raise RuntimeError("No handler matched")
                except Exception as exc:
                    for eh in self.exception_handlers:
                        if eh.can_handle(handler_input, exc):
                            return eh.handle(handler_input, exc)
                    raise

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


def _make_hi(
    rb_cls: Any,
    *,
    object_type: str = "IntentRequest",
    intent_name: str | None = None,
    slot_value: str | None = None,
    person_id: str | None = "amzn1.ask.person.USER1",
    app_id: str = "amzn1.ask.skill.expected-123",
    session_attrs: dict[str, Any] | None = None,
    enqueued: list[Any] | None = None,
    is_new_session: bool = False,
) -> Any:
    slots = {"pergunta": SimpleNamespace(value=slot_value)} if slot_value is not None else {}
    intent = SimpleNamespace(name=intent_name, slots=slots) if intent_name else None
    person = SimpleNamespace(person_id=person_id) if person_id else None
    factory = (
        SimpleNamespace(
            get_directive_service=lambda: SimpleNamespace(
                enqueue=lambda req: enqueued.append(req)
            )
        )
        if enqueued is not None
        else None
    )
    return SimpleNamespace(
        request_envelope=SimpleNamespace(
            session=SimpleNamespace(
                new=is_new_session,
                user=SimpleNamespace(user_id="amzn1.ask.account.ACC1"),
            ),
            request=SimpleNamespace(
                object_type=object_type,
                request_id="req-99",
                intent=intent,
            ),
            context=SimpleNamespace(
                system=SimpleNamespace(
                    person=person,
                    application=SimpleNamespace(application_id=app_id),
                )
            ),
        ),
        attributes_manager=SimpleNamespace(
            session_attributes=session_attrs if session_attrs is not None else {}
        ),
        service_client_factory=factory,
        response_builder=rb_cls(),
    )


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

    def test_all_handlers_skill_id_check_and_global_exception_handler(self) -> None:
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

            # 1. Fallback de configuração ausente
            lambda_function.reset_cached_handler()
            misconfigured_hi = _make_hi(rb_cls, object_type="LaunchRequest", person_id=None)
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
                lambda_function.reset_cached_handler()
                out = lambda_function.lambda_handler(misconfigured_hi, None)
            self.assertIn("A chave da API do Gemini", out["speech"])
            self.assertNotIn("<voice ", out["speech"])
            self.assertTrue(out["should_end_session"])

            # 2. Testa todos os handlers + ALEXA_SKILL_ID
            cfg = AppConfig(
                api_key="AIzaTestKey12345678901234567890",
                enable_progressive_response=True,
                alexa_skill_id="amzn1.ask.skill.expected-123",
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

            # Rejeita Skill ID desconhecido
            bad_app_hi = _make_hi(
                rb_cls,
                object_type="LaunchRequest",
                app_id="amzn1.ask.skill.other",
            )
            with self.assertRaises(PermissionError):
                skill_fn(bad_app_hi)

            session: dict[str, Any] = {}
            enqueued: list[Any] = []

            launch_hi = _make_hi(rb_cls, object_type="LaunchRequest", session_attrs=session)
            launch_res = skill_fn(launch_hi)
            self.assertIn("Alexa", launch_res["speech"])

            query_res = skill_fn(
                _make_hi(
                    rb_cls,
                    intent_name="ExplicarIntent",
                    slot_value="o motor",
                    session_attrs=session,
                    enqueued=enqueued,
                )
            )
            self.assertEqual(len(enqueued), 1)
            self.assertIn("Motor usa eletromagnetismo.", query_res["speech"])

            repeat_res = skill_fn(
                _make_hi(rb_cls, intent_name="AMAZON.RepeatIntent", session_attrs=session)
            )
            self.assertIn("Motor usa eletromagnetismo.", repeat_res["speech"])

            clear_res = skill_fn(
                _make_hi(rb_cls, intent_name="LimparContextoIntent", session_attrs=session)
            )
            self.assertFalse(clear_res.get("should_end_session", False))

            help_res = skill_fn(_make_hi(rb_cls, intent_name="AMAZON.HelpIntent"))
            self.assertIn("chame a Alexa", help_res["speech"])

            fallback_res = skill_fn(_make_hi(rb_cls, intent_name="AMAZON.FallbackIntent"))
            self.assertIn("cortado", fallback_res["speech"])

            stop_res = skill_fn(_make_hi(rb_cls, intent_name="AMAZON.StopIntent"))
            self.assertTrue(stop_res["should_end_session"])

            ended_res = skill_fn(_make_hi(rb_cls, object_type="SessionEndedRequest"))
            self.assertEqual(ended_res, {})

            handoff_res = skill_fn(_make_hi(rb_cls, intent_name="DevolverAlexaIntent"))
            expected_tag = '<alexa:name type="first" personId="amzn1.ask.person.USER1"/>'
            self.assertTrue(handoff_res["should_end_session"])
            self.assertIn(expected_tag, handoff_res["speech"])

            # MemoryIntentHandler + One-Shot
            mem_save = skill_fn(
                _make_hi(
                    rb_cls,
                    intent_name="LembrarFatoIntent",
                    slot_value="faço faculdade",
                )
            )
            self.assertIn("faço faculdade", mem_save["speech"])

            mem_list = skill_fn(_make_hi(rb_cls, intent_name="ConsultarMemoriaIntent"))
            self.assertIn("Ainda não anotei", mem_list["speech"])

            mem_clear = skill_fn(_make_hi(rb_cls, intent_name="EsquecerMemoriaIntent"))
            self.assertIn("apaguei", mem_clear["speech"])

            one_shot_res = skill_fn(
                _make_hi(
                    rb_cls,
                    intent_name="ExplicarIntent",
                    slot_value="o motor",
                    is_new_session=True,
                )
            )
            self.assertTrue(one_shot_res["should_end_session"])
            self.assertNotIn("reprompt", one_shot_res)

            # 3. GlobalExceptionHandler captura erro inesperado
            err_res = skill_fn(_make_hi(rb_cls, object_type="UnknownRequestType"))
            self.assertIn("imprevisto", err_res["speech"])
            self.assertIn("Pode repetir", err_res["reprompt"])

    def test_simulate_local_routing_and_dotenv_loader(self) -> None:
        self.assertEqual(
            _route_utterance("como funciona o sol"),
            ("ComoIntent", "funciona o sol"),
        )
        self.assertEqual(
            _route_utterance("como"),
            ("ComoIntent", None),
        )
        self.assertEqual(
            _route_utterance("me explicar a gravidade"),
            ("ExplicarIntent", "a gravidade"),
        )
        self.assertEqual(
            _route_utterance("pesquisar cotação do euro"),
            ("PesquisarIntent", "cotação do euro"),
        )
        self.assertEqual(
            _route_utterance("frase livre qualquer"),
            ("ConversaLivreIntent", "frase livre qualquer"),
        )
        self.assertEqual(
            _ssml_to_plain_speech(
                '<voice name="Ricardo">Opa, A &amp; B, '
                '<alexa:name type="first" personId="amzn1.ask.person.X"/>?</voice>',
                fallback_name="Thiago",
            ),
            "Opa, A & B, Thiago?",
        )

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                'TEST_SIM_VAR="valor_teste"\nTEST_INLINE=low # comentario\n# comentario\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TEST_SIM_VAR", None)
                os.environ.pop("TEST_INLINE", None)
                _load_dotenv(env_file)
                self.assertEqual(os.environ.get("TEST_SIM_VAR"), "valor_teste")
                self.assertEqual(os.environ.get("TEST_INLINE"), "low")
                os.environ.pop("TEST_SIM_VAR", None)
                os.environ.pop("TEST_INLINE", None)


if __name__ == "__main__":
    unittest.main()
