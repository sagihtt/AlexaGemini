"""Testes integrados da camada de aplicação AssistantService."""

from __future__ import annotations

import unittest
from typing import Any

import tests  # noqa: F401

from src.assistant_service import AssistantService
from src.config import AppConfig
from src.conversation import ConversationManager
from src.exceptions import (
    GeminiAuthError,
    GeminiBlockedError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from src.models import GeminiResponse, GroundingSource, SpeakerIdentity
from src.profile_resolver import ACCOUNT_NAME_SESSION_KEY


def _pick_first(options: Any) -> Any:
    return options[0]


class StubGeminiClient:
    def __init__(self, outcome: GeminiResponse | Exception) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def generate_reply(
        self,
        user_text: str,
        history: list[Any],
        *,
        speaker_name: str | None = None,
        speaker_note: str | None = None,
        request_started_at: float | None = None,
    ) -> GeminiResponse:
        self.calls.append(
            {
                "user_text": user_text,
                "history": list(history),
                "speaker_name": speaker_name,
                "speaker_note": speaker_note,
                "request_started_at": request_started_at,
            }
        )
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _service_with(
    outcome: GeminiResponse | Exception,
    *,
    voice_name: str = "Camila",
) -> tuple[AssistantService, StubGeminiClient]:
    cfg = AppConfig(api_key="AIzaTestKey12345678901234567890", voice_name=voice_name)
    stub = StubGeminiClient(outcome)
    service = AssistantService(
        config=cfg,
        gemini_client=stub,  # type: ignore[arg-type]
        conversation=ConversationManager(max_turns=6, max_session_bytes=12000),
        chooser=_pick_first,
    )
    return service, stub


class AssistantServiceTest(unittest.TestCase):
    def test_launch_with_voice_id_uses_alexa_name_tag_and_clean_card(self) -> None:
        service, _ = _service_with(
            GeminiResponse(text="Ok", model_used="gemini-4-hydrogen", latency_ms=100)
        )
        speaker = SpeakerIdentity(person_id="amzn1.ask.person.DEMO123")
        reply = service.handle_launch(speaker=speaker)

        self.assertEqual(
            reply.speech,
            '<voice name="Camila"><prosody pitch="+3%" rate="101%">'
            'Opa, a Alexa me chamou, precisa de algo, '
            '<alexa:name type="first" personId="amzn1.ask.person.DEMO123"/>?</prosody></voice>',
        )
        self.assertEqual(reply.card_content, "Opa, a Alexa me chamou, precisa de algo?")
        self.assertNotIn("<alexa:name", reply.card_content)
        self.assertNotIn("<prosody", reply.card_content)
        self.assertIn("<alexa:name", reply.reprompt or "")
        self.assertFalse(reply.should_end_session)

    def test_launch_with_display_name_greets_user_by_name_and_clean_card(self) -> None:
        service, _ = _service_with(
            GeminiResponse(text="Ok", model_used="gemini-4-hydrogen", latency_ms=100)
        )
        speaker = SpeakerIdentity(display_name="Thiago")
        reply = service.handle_launch(speaker=speaker)

        self.assertEqual(
            reply.speech,
            '<voice name="Camila"><prosody pitch="+3%" rate="101%">'
            "Opa, a Alexa me chamou, precisa de algo, Thiago?</prosody></voice>",
        )
        self.assertEqual(reply.card_content, "Opa, a Alexa me chamou, precisa de algo, Thiago?")
        self.assertIn('<voice name="Camila">', reply.reprompt or "")
        self.assertIn('<break time="220ms"/>', reply.reprompt or "")

    def test_query_updates_history_forwards_speaker_profile_and_preserves_account(self) -> None:
        response = GeminiResponse(
            text="**Brasília** é a capital do Brasil.",
            model_used="gemini-4-hydrogen",
            latency_ms=420,
            sources=(GroundingSource(title="IBGE", uri="https://ibge.gov.br"),),
        )
        service, stub = _service_with(response)
        speaker = SpeakerIdentity(display_name="Thiago", profile_note="direto")
        session: dict[str, Any] = {ACCOUNT_NAME_SESSION_KEY: "Thiago"}

        first = service.handle_query(
            "QualIntent",
            "a capital do Brasil",
            session,
            speaker=speaker,
            request_started_at=123.4,
        )
        self.assertEqual(
            first.speech,
            '<voice name="Camila">Brasília é a capital do Brasil.</voice>',
        )
        self.assertIn("IBGE (https://ibge.gov.br)", first.card_content)
        self.assertNotIn("<voice", first.card_content)
        self.assertEqual(stub.calls[0]["user_text"], "Qual a capital do Brasil")
        self.assertEqual(stub.calls[0]["speaker_name"], "Thiago")
        self.assertEqual(stub.calls[0]["speaker_note"], "direto")
        self.assertEqual(stub.calls[0]["request_started_at"], 123.4)
        self.assertFalse(first.should_end_session)

        repeated = service.handle_repeat(session, speaker=speaker)
        self.assertEqual(repeated.speech, first.speech)
        self.assertEqual(repeated.speech.count("<voice "), 1)
        self.assertEqual(repeated.card_content, first.card_content)

        service.handle_query(
            "PerguntarIntent",
            "e qual a população dela",
            session,
            speaker=speaker,
        )
        self.assertEqual(len(stub.calls[1]["history"]), 2)

        cleared = service.handle_clear_history(session, speaker=speaker)
        self.assertIn("Thiago", cleared.speech)
        self.assertEqual(session[ACCOUNT_NAME_SESSION_KEY], "Thiago")

        empty_repeat = service.handle_repeat(session, speaker=speaker)
        self.assertIn("Ainda nem comecei", empty_repeat.speech)
        self.assertIn("Thiago", empty_repeat.speech)

    def test_empty_slot_personalizes_prompt_without_calling_api(self) -> None:
        response = GeminiResponse(text="Ok", model_used="gemini-4-hydrogen", latency_ms=100)
        service, stub = _service_with(response)
        reply = service.handle_query(
            "ComoIntent",
            "   ",
            {},
            speaker=SpeakerIdentity(display_name="Thiago"),
        )
        self.assertEqual(len(stub.calls), 0)
        self.assertIn("Não peguei sua pergunta direito, Thiago", reply.speech)

    def test_error_mapping_returns_friendly_speech_and_keeps_history_clean(self) -> None:
        error_cases = [
            (GeminiAuthError("bad key"), "recusada"),
            (GeminiRateLimitError("429"), "fila no servidor"),
            (GeminiTimeoutError("timeout"), "Alexa já tá me apressando"),
            (GeminiBlockedError("safety"), "regras de segurança"),
            (GeminiServiceError("500", retryable=True), "travada do meu lado"),
        ]
        speaker = SpeakerIdentity(display_name="Thiago")
        for exc, expected_fragment in error_cases:
            with self.subTest(exc=type(exc).__name__):
                service, _ = _service_with(exc)
                session: dict[str, Any] = {}
                reply = service.handle_query("PerguntarIntent", "teste", session, speaker=speaker)
                self.assertIn(expected_fragment, reply.speech)
                self.assertIn('<voice name="Camila">', reply.speech)
                self.assertEqual(session, {})
                self.assertFalse(reply.should_end_session)
                if isinstance(exc, GeminiTimeoutError):
                    self.assertIn("Thiago", reply.speech)

    def test_handoff_help_fallback_and_stop(self) -> None:
        service, _ = _service_with(
            GeminiResponse(text="Ok", model_used="gemini-4-hydrogen", latency_ms=100)
        )
        person_speaker = SpeakerIdentity(person_id="amzn1.ask.person.DEMO123")
        handoff = service.handle_handoff_to_alexa(speaker=person_speaker)
        expected_tag = '<alexa:name type="first" personId="amzn1.ask.person.DEMO123"/>'
        self.assertTrue(handoff.should_end_session)
        self.assertIn("Alexa", handoff.speech)
        self.assertIn(expected_tag, handoff.speech)
        self.assertIn('<voice name="Camila">', handoff.speech)
        self.assertNotIn("<alexa:name", handoff.card_content)

        self.assertIn("chame a Alexa", service.handle_help().speech)
        self.assertIn("Alexa me passou meio cortado", service.handle_fallback().speech)

        stop_reply = service.handle_stop(speaker=SpeakerIdentity(display_name="Thiago"))
        self.assertTrue(stop_reply.should_end_session)
        self.assertIn("Alexa", stop_reply.speech)
        self.assertIn("Thiago", stop_reply.speech)


if __name__ == "__main__":
    unittest.main()
