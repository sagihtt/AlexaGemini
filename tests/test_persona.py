"""Testes das falas personalizadas e higienização de nomes."""

from __future__ import annotations

import unittest

import tests  # noqa: F401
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
    sanitize_user_name,
)


def _pick_first(options: tuple[str, ...] | list[str]) -> str:
    return options[0]


class PersonaTest(unittest.TestCase):
    def test_sanitize_user_name_keeps_first_name_and_cleans_noise(self) -> None:
        self.assertEqual(sanitize_user_name("  thiago azenha  "), "Thiago")
        self.assertEqual(sanitize_user_name("Maria!"), "Maria")
        self.assertEqual(sanitize_user_name("Ana-Clara Silva"), "Ana-Clara")
        self.assertIsNone(sanitize_user_name(None))
        self.assertIsNone(sanitize_user_name("   "))
        self.assertIsNone(sanitize_user_name("12345"))

    def test_launch_greeting_with_and_without_name(self) -> None:
        greeting, reprompt = build_launch_greeting("Thiago", chooser=_pick_first)  # type: ignore[arg-type]
        self.assertEqual(greeting, "Opa, a Alexa me chamou, precisa de algo, Thiago?")
        self.assertIn("Thiago", reprompt)

        generic, generic_reprompt = build_launch_greeting(None, chooser=_pick_first)  # type: ignore[arg-type]
        self.assertEqual(generic, "Opa, a Alexa me chamou, precisa de algo?")
        self.assertNotIn("{name}", generic)
        self.assertTrue(generic_reprompt)

    def test_handoff_stop_clear_and_other_replies(self) -> None:
        self.assertIn("Thiago", build_handoff_to_alexa("Thiago", chooser=_pick_first))  # type: ignore[arg-type]
        self.assertIn("Alexa", build_handoff_to_alexa(None, chooser=_pick_first))  # type: ignore[arg-type]

        self.assertIn("Thiago", build_stop_goodbye("Thiago", chooser=_pick_first))  # type: ignore[arg-type]
        self.assertIn("Alexa", build_stop_goodbye(None, chooser=_pick_first))  # type: ignore[arg-type]

        cleared, cleared_reprompt = build_clear_history_reply("Thiago", chooser=_pick_first)  # type: ignore[arg-type]
        self.assertIn("Thiago", cleared)
        self.assertTrue(cleared_reprompt)

        self.assertIn("Thiago", build_repeat_empty_reply("Thiago"))
        self.assertIn("chame a Alexa", build_help_reply())
        self.assertIn("Alexa", build_fallback_reply())
        self.assertIn("Alexa", build_timeout_reply())
        self.assertTrue(build_rate_limit_reply())


if __name__ == "__main__":
    unittest.main()
