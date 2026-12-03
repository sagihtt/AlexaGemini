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
from src.memory_store import UserMemoryStore
from src.models import GeminiResponse, GroundingSource, SpeakerIdentity
from src.profile_resolver import ACCOUNT_NAME_SESSION_KEY
from src.speech_formatter import SFX_CLEAR, SFX_EXIT, SFX_LAUNCH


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
        speaker_facts: Any = (),
        deep_mode: bool = False,
        request_started_at: float | None = None,
    ) -> GeminiResponse:
        self.calls.append(
            {
                "user_text": user_text,
                "history": list(history),
                "speaker_name": speaker_name,
                "speaker_note": speaker_note,
                "speaker_facts": tuple(speaker_facts),
                "deep_mode": deep_mode,
                "request_started_at": request_started_at,
            }
        )
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _service_with(
    outcome: GeminiResponse | Exception,
    *,
    voice_name: str = "",
    enable_sound_effects: bool = True,
) -> tuple[AssistantService, StubGeminiClient]:
    cfg = AppConfig(
        api_key="AIzaTestKey12345678901234567890",
        voice_name=voice_name,
        enable_sound_effects=enable_sound_effects,
    )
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
            f'<audio src="{SFX_LAUNCH}"/>'
            '<prosody pitch="+3%" rate="101%">'
            'A Alexa me chamou, precisa de algo, '
            '<alexa:name type="first" personId="amzn1.ask.person.DEMO123"/>?</prosody>',
        )
        self.assertEqual(reply.card_content, "A Alexa me chamou, precisa de algo?")
        self.assertNotIn("<voice", reply.speech)
        self.assertNotIn("<audio", reply.card_content)
        self.assertNotIn("<audio", reply.reprompt or "")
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
            f'<audio src="{SFX_LAUNCH}"/>'
            '<prosody pitch="+3%" rate="101%">'
            "A Alexa me chamou, precisa de algo, Thiago?</prosody>",
        )
        self.assertEqual(reply.card_content, "A Alexa me chamou, precisa de algo, Thiago?")
        self.assertNotIn("<voice", reply.reprompt or "")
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
            "Brasília é a capital do Brasil.",
        )
        self.assertNotIn("<audio", first.speech)
        self.assertNotIn("<voice", first.speech)
        self.assertIn("IBGE (https://ibge.gov.br)", first.card_content)
        self.assertNotIn("<voice", first.card_content)
        self.assertEqual(stub.calls[0]["user_text"], "Qual a capital do Brasil")
        self.assertEqual(stub.calls[0]["speaker_name"], "Thiago")
        self.assertEqual(stub.calls[0]["speaker_note"], "direto")
        self.assertEqual(stub.calls[0]["request_started_at"], 123.4)
        self.assertFalse(first.should_end_session)

        repeated = service.handle_repeat(session, speaker=speaker)
        self.assertEqual(repeated.speech, first.speech)
        self.assertEqual(repeated.card_content, first.card_content)

        service.handle_query(
            "PerguntarIntent",
            "e qual a população dela",
            session,
            speaker=speaker,
        )
        self.assertEqual(len(stub.calls[1]["history"]), 2)

        cleared = service.handle_clear_history(session, speaker=speaker)
        self.assertTrue(cleared.speech.startswith(f'<audio src="{SFX_CLEAR}"/>'))
        self.assertIn("Thiago", cleared.speech)
        self.assertNotIn("<audio", cleared.card_content)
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
                self.assertNotIn("<voice", reply.speech)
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
        self.assertTrue(handoff.speech.endswith(f'<audio src="{SFX_EXIT}"/>'))
        self.assertIn("Alexa", handoff.speech)
        self.assertIn(expected_tag, handoff.speech)
        self.assertNotIn("<voice", handoff.speech)
        self.assertNotIn("<audio", handoff.card_content)
        self.assertNotIn("<alexa:name", handoff.card_content)

        self.assertIn("chame a Alexa", service.handle_help().speech)
        self.assertIn("Alexa me passou meio cortado", service.handle_fallback().speech)

        stop_reply = service.handle_stop(speaker=SpeakerIdentity(display_name="Thiago"))
        self.assertTrue(stop_reply.should_end_session)
        self.assertTrue(stop_reply.speech.endswith(f'<audio src="{SFX_EXIT}"/>'))
        self.assertIn("Alexa", stop_reply.speech)
        self.assertIn("Thiago", stop_reply.speech)

    def test_sound_effects_disabled_omits_audio_tags(self) -> None:
        service, _ = _service_with(
            GeminiResponse(text="Ok", model_used="gemini-4-hydrogen", latency_ms=100),
            enable_sound_effects=False,
        )
        speaker = SpeakerIdentity(display_name="Thiago")
        self.assertNotIn("<audio", service.handle_launch(speaker=speaker).speech)
        self.assertNotIn("<audio", service.handle_clear_history({}, speaker=speaker).speech)
        self.assertNotIn("<audio", service.handle_handoff_to_alexa(speaker=speaker).speech)
        self.assertNotIn("<audio", service.handle_stop(speaker=speaker).speech)

    def test_google_tts_replaces_speech_with_audio_and_falls_back_when_none(self) -> None:
        class StubTts:
            def __init__(self, url: str | None) -> None:
                self.url = url
                self.calls: list[dict[str, Any]] = []

            def synthesize_to_url(
                self,
                plain_text: str,
                *,
                request_started_at: float | None = None,
                cacheable: bool = False,
            ) -> str | None:
                self.calls.append(
                    {
                        "plain_text": plain_text,
                        "request_started_at": request_started_at,
                        "cacheable": cacheable,
                    }
                )
                return self.url

        cfg = AppConfig(
            api_key="AIzaTestKey12345678901234567890",
            google_tts_enabled=True,
        )
        stub_gemini = StubGeminiClient(
            GeminiResponse(
                text="**Brasília** é a capital.",
                model_used="gemini-4-hydrogen",
                latency_ms=100,
            )
        )
        tts_hit = StubTts("https://bucket.s3.amazonaws.com/Media/tts/demo.mp3?a=1&b=2")
        service_hit = AssistantService(
            config=cfg,
            gemini_client=stub_gemini,  # type: ignore[arg-type]
            conversation=ConversationManager(),
            chooser=_pick_first,
            tts_synthesizer=tts_hit,
        )

        launch = service_hit.handle_launch(speaker=SpeakerIdentity(display_name="Thiago"))
        self.assertEqual(
            launch.speech,
            f'<audio src="{SFX_LAUNCH}"/>'
            '<audio src="https://bucket.s3.amazonaws.com/Media/tts/demo.mp3?a=1&amp;b=2"/>',
        )
        self.assertEqual(
            launch.reprompt,
            '<audio src="https://bucket.s3.amazonaws.com/Media/tts/demo.mp3?a=1&amp;b=2"/>',
        )
        self.assertTrue(tts_hit.calls[0]["cacheable"])
        self.assertTrue(tts_hit.calls[1]["cacheable"])

        query_reply = service_hit.handle_query("QualIntent", "capital", {}, request_started_at=50.0)
        self.assertEqual(
            query_reply.speech,
            '<audio src="https://bucket.s3.amazonaws.com/Media/tts/demo.mp3?a=1&amp;b=2"/>',
        )
        self.assertEqual(
            query_reply.reprompt,
            '<audio src="https://bucket.s3.amazonaws.com/Media/tts/demo.mp3?a=1&amp;b=2"/>',
        )
        self.assertFalse(tts_hit.calls[2]["cacheable"])
        self.assertEqual(tts_hit.calls[2]["request_started_at"], 50.0)
        self.assertTrue(tts_hit.calls[3]["cacheable"])
        self.assertEqual(tts_hit.calls[3]["request_started_at"], 50.0)

        tts_miss = StubTts(None)
        service_miss = AssistantService(
            config=cfg,
            gemini_client=stub_gemini,  # type: ignore[arg-type]
            conversation=ConversationManager(),
            chooser=_pick_first,
            tts_synthesizer=tts_miss,
        )
        fallback_reply = service_miss.handle_query("QualIntent", "capital", {})
        self.assertEqual(fallback_reply.speech, "Brasília é a capital.")

    def test_one_shot_natural_farewell_persistent_memory_and_adaptive_depth(self) -> None:
        long_text = ("Explicação bem completa passo a passo. " * 25).strip()
        cfg = AppConfig(
            api_key="AIzaTestKey12345678901234567890",
            max_speech_chars=650,
            deep_max_speech_chars=1200,
        )
        stub = StubGeminiClient(
            GeminiResponse(text=long_text, model_used="gemini-4-hydrogen", latency_ms=200)
        )
        mem = UserMemoryStore(cfg)
        service = AssistantService(
            config=cfg,
            gemini_client=stub,  # type: ignore[arg-type]
            conversation=ConversationManager(),
            chooser=_pick_first,
            memory_store=mem,
        )
        speaker = SpeakerIdentity(person_id="amzn1.ask.person.THIAGO", display_name="Thiago")

        # 1. Comando de memória permanente sem chamar Gemini
        save_res = service.handle_query(
            "ConversaLivreIntent",
            "lembra que eu estudo redes à noite",
            {},
            speaker=speaker,
        )
        self.assertIn("estudo redes à noite", save_res.speech)
        self.assertEqual(len(stub.calls), 0)

        list_res = service.handle_query(
            "ConversaLivreIntent",
            "o que você lembra sobre mim?",
            {},
            speaker=speaker,
        )
        self.assertIn("estudo redes à noite", list_res.speech)
        self.assertEqual(len(stub.calls), 0)

        # 2. Pergunta em modo profundo + One-Shot (fecha sessão direto)
        session_one: dict[str, Any] = {}
        deep_one_shot = service.handle_query(
            "ConversaLivreIntent",
            "me explica passo a passo o protocolo TCP",
            session_one,
            speaker=speaker,
            one_shot=True,
        )
        self.assertTrue(deep_one_shot.should_end_session)
        self.assertIsNone(deep_one_shot.reprompt)
        self.assertGreater(len(deep_one_shot.speech), 660)
        self.assertTrue(stub.calls[0]["deep_mode"])
        self.assertEqual(stub.calls[0]["speaker_facts"], ("eu estudo redes à noite",))

        # 3. Nova sessão vazia puxa automaticamente os turnos recentes da memória!
        fresh_session: dict[str, Any] = {}
        follow_up = service.handle_query(
            "ConversaLivreIntent",
            "qual a porta padrão do HTTPS?",
            fresh_session,
            speaker=speaker,
            one_shot=False,
        )
        self.assertFalse(follow_up.should_end_session)
        self.assertEqual(len(stub.calls[1]["history"]), 2)

        # 4. Despedida natural no meio da conversa encerra sem chamar Gemini
        farewell = service.handle_query(
            "ConversaLivreIntent",
            "valeu, era só isso!",
            fresh_session,
            speaker=speaker,
        )
        self.assertTrue(farewell.should_end_session)
        self.assertTrue(farewell.speech.endswith(f'<audio src="{SFX_EXIT}"/>'))
        self.assertEqual(len(stub.calls), 2)


if __name__ == "__main__":
    unittest.main()
