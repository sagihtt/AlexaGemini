"""Testes das falas personalizadas e higienização de identificadores."""

from __future__ import annotations

import unittest

import tests  # noqa: F401
from src.models import PersonalizedMessage
from src.persona import (
    build_clear_history_reply,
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


def _pick_first(options: tuple[PersonalizedMessage, ...] | list[PersonalizedMessage]) -> PersonalizedMessage:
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
        greeting, reprompt = build_launch_greeting(chooser=_pick_first)  # type: ignore[arg-type]
        self.assertEqual(greeting.named_template, "Opa, a Alexa me chamou, precisa de algo, {name}?")
        self.assertEqual(greeting.generic_text, "Opa, a Alexa me chamou, precisa de algo?")
        self.assertIn("{name}", reprompt.named_template)
        self.assertNotIn("{name}", reprompt.generic_text)

    def test_handoff_stop_clear_and_static_replies(self) -> None:
        handoff = build_handoff_to_alexa(chooser=_pick_first)  # type: ignore[arg-type]
        self.assertIn("{name}", handoff.named_template)
        self.assertIn("Alexa", handoff.generic_text)

        stop_msg = build_stop_goodbye(chooser=_pick_first)  # type: ignore[arg-type]
        self.assertIn("{name}", stop_msg.named_template)
        self.assertIn("Alexa", stop_msg.generic_text)

        cleared, cleared_reprompt = build_clear_history_reply(chooser=_pick_first)  # type: ignore[arg-type]
        self.assertIn("{name}", cleared.named_template)
        self.assertIn("{name}", cleared_reprompt.named_template)

        repeat_empty = build_repeat_empty_reply()
        self.assertIn("{name}", repeat_empty.named_template)

        self.assertIn("chame a Alexa", build_help_reply())
        self.assertIn("Alexa", build_fallback_reply())
        self.assertIn("Alexa", build_timeout_reply())
        self.assertTrue(build_rate_limit_reply())


if __name__ == "__main__":
    unittest.main()
