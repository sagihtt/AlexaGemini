"""Testes das falas personalizadas, higienização e validade XML de todo o catálogo."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from collections.abc import Sequence

import tests  # noqa: F401

from src.models import PersonalizedMessage, SpeakerIdentity
from src.persona import (
    _CLEAR_MESSAGES,
    _CLEAR_REPROMPT,
    _EMPTY_SLOT_MESSAGE,
    _HANDOFF_MESSAGES,
    _LAUNCH_MESSAGES,
    _LAUNCH_REPROMPT,
    _REPEAT_EMPTY_MESSAGE,
    _STOP_MESSAGES,
    _TIMEOUT_MESSAGE,
    build_clear_history_reply,
    build_empty_slot_reply,
    build_fallback_reply,
    build_handoff_to_alexa,
    build_help_reply,
    build_launch_greeting,
    build_rate_limit_reply,
    build_repeat_empty_reply,
    build_stop_goodbye,
    build_timeout_reply,
    sanitize_person_id,
    sanitize_user_name,
)
from src.speech_formatter import render_personalized_card, render_personalized_ssml


def _pick_first(options: Sequence[PersonalizedMessage]) -> PersonalizedMessage:
    return options[0]


class PersonaTest(unittest.TestCase):
    def test_sanitize_user_name_keeps_first_name_and_cleans_noise(self) -> None:
        self.assertEqual(sanitize_user_name("  thiago azenha  "), "Thiago")
        self.assertEqual(sanitize_user_name("Maria!"), "Maria")
        self.assertEqual(sanitize_user_name("Ana-Clara Silva"), "Ana-Clara")
        self.assertIsNone(sanitize_user_name(None))
        self.assertIsNone(sanitize_user_name("   "))
        self.assertIsNone(sanitize_user_name("12345"))

    def test_sanitize_person_id_blocks_xml_injection_and_malformed_ids(self) -> None:
        self.assertEqual(
            sanitize_person_id(" amzn1.ask.person.ABC_123:xyz "),
            "amzn1.ask.person.ABC_123:xyz",
        )
        self.assertIsNone(sanitize_person_id(None))
        self.assertIsNone(sanitize_person_id("abc"))
        self.assertIsNone(sanitize_person_id('amzn1"/><script>alert(1)</script>'))
        self.assertIsNone(sanitize_person_id("id com espaco"))

    def test_launch_greeting_returns_pure_personalized_messages(self) -> None:
        greeting, reprompt = build_launch_greeting(chooser=_pick_first)
        self.assertEqual(
            greeting.named_template,
            "Opa, a Alexa me chamou, precisa de algo, {name}?",
        )
        self.assertEqual(greeting.generic_text, "Opa, a Alexa me chamou, precisa de algo?")
        self.assertIn("{name}", reprompt.named_template)
        self.assertNotIn("{name}", reprompt.generic_text)

    def test_handoff_stop_clear_and_static_replies(self) -> None:
        handoff = build_handoff_to_alexa(chooser=_pick_first)
        self.assertIn("{name}", handoff.named_template)
        self.assertIn("Alexa", handoff.generic_text)

        stop_msg = build_stop_goodbye(chooser=_pick_first)
        self.assertIn("{name}", stop_msg.named_template)
        self.assertIn("Alexa", stop_msg.generic_text)

        cleared, cleared_reprompt = build_clear_history_reply(chooser=_pick_first)
        self.assertIn("{name}", cleared.named_template)
        self.assertIn("{name}", cleared_reprompt.named_template)

        repeat_empty = build_repeat_empty_reply()
        self.assertIn("{name}", repeat_empty.named_template)

        empty_slot = build_empty_slot_reply()
        self.assertIn("{name}", empty_slot.named_template)

        timeout_msg = build_timeout_reply()
        self.assertIn("{name}", timeout_msg.named_template)
        self.assertIn("Alexa", timeout_msg.generic_text)

        self.assertIn("chame a Alexa", build_help_reply())
        self.assertIn("Alexa", build_fallback_reply())
        self.assertTrue(build_rate_limit_reply())

    def test_all_personalized_messages_produce_valid_xml_across_all_speaker_modes(self) -> None:
        catalog = (
            *_LAUNCH_MESSAGES,
            _LAUNCH_REPROMPT,
            *_HANDOFF_MESSAGES,
            *_STOP_MESSAGES,
            *_CLEAR_MESSAGES,
            _CLEAR_REPROMPT,
            _REPEAT_EMPTY_MESSAGE,
            _EMPTY_SLOT_MESSAGE,
            _TIMEOUT_MESSAGE,
        )
        speakers = (
            SpeakerIdentity(person_id="amzn1.ask.person.TEST123"),
            SpeakerIdentity(display_name="Thiago"),
            SpeakerIdentity(),
            None,
        )
        for msg in catalog:
            self.assertIn("{name}", msg.named_template)
            self.assertNotIn("{name}", msg.generic_text)
            for speaker in speakers:
                ssml = render_personalized_ssml(
                    msg,
                    speaker,
                    voice_name="Camila",
                    expressive=True,
                )
                ET.fromstring(f'<speak xmlns:alexa="https://developer.amazon.com/alexa">{ssml}</speak>')
                card = render_personalized_card(msg, speaker)
                self.assertNotIn("<voice", card)
                self.assertNotIn("<alexa:name", card)
                self.assertNotIn("{name}", card)


if __name__ == "__main__":
    unittest.main()
