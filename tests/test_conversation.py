"""Testes de memória conversacional e controle de payload na sessão Alexa."""

from __future__ import annotations

import json
import unittest

import tests  # noqa: F401

from src.conversation import HISTORY_KEY, ConversationManager


class ConversationManagerTest(unittest.TestCase):
    def test_appends_and_trims_to_max_turns_preserving_user_start(self) -> None:
        manager = ConversationManager(max_turns=4, max_session_bytes=12000)
        session: dict = {}

        manager.append_exchange(session, "P1", "R1")
        manager.append_exchange(session, "P2", "R2")
        manager.append_exchange(session, "P3", "R3")

        history = manager.get_history(session)
        self.assertEqual(len(history), 4)
        self.assertEqual(history[0].role, "user")
        self.assertEqual([t.text for t in history], ["P2", "R2", "P3", "R3"])

    def test_enforces_max_session_bytes_across_history_and_saved_reply(self) -> None:
        manager = ConversationManager(max_turns=6, max_session_bytes=450)
        session: dict = {"account_given_name": "Thiago"}

        manager.append_exchange(session, "Pergunta um " * 5, "Resposta um " * 5)
        manager.save_last_reply(session, "Fala um " * 5, "Card um " * 8)

        manager.append_exchange(session, "Pergunta dois " * 5, "Resposta dois " * 5)
        manager.save_last_reply(session, "Fala dois " * 5, "Card dois " * 10)

        total_bytes = len(json.dumps(session, ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(total_bytes, 450)
        self.assertIsNotNone(manager.get_last_reply(session))

    def test_single_user_turn_is_not_duplicated_as_model_and_huge_speech_is_dropped(self) -> None:
        manager = ConversationManager(max_turns=6, max_session_bytes=300)
        session: dict = {HISTORY_KEY: [{"role": "user", "text": "Pergunta longa " * 20}]}
        manager.save_last_reply(session, "<voice>" + ("a" * 500) + "</voice>", "Card")

        history = manager.get_history(session)
        self.assertTrue(all(t.role == "user" for t in history))
        total_bytes = len(json.dumps(session, ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(total_bytes, 300)
        self.assertIsNone(manager.get_last_reply(session))

    def test_ignores_malformed_session_entries(self) -> None:
        manager = ConversationManager()
        session = {
            HISTORY_KEY: [
                "invalido",
                {"role": "system", "text": "nao aceito"},
                {"role": "user", "text": "   "},
                {"role": "user", "text": "Oi"},
            ]
        }
        history = manager.get_history(session)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].text, "Oi")

    def test_save_repeat_and_clear(self) -> None:
        manager = ConversationManager()
        session: dict = {}
        self.assertIsNone(manager.get_last_reply(session))

        manager.append_exchange(session, "Oi", "Olá")
        manager.save_last_reply(session, "Olá", "Olá completo")
        self.assertEqual(manager.get_last_reply(session), ("Olá", "Olá completo"))

        manager.clear(session)
        self.assertEqual(manager.get_history(session), [])
        self.assertIsNone(manager.get_last_reply(session))


if __name__ == "__main__":
    unittest.main()
