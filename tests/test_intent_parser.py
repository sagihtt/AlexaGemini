"""Testes de reconstrução de perguntas a partir dos intents da Alexa."""

from __future__ import annotations

import unittest

import tests  # noqa: F401
from src.intent_parser import INTENT_PREFIXES, build_user_prompt, is_query_intent


class IntentParserTest(unittest.TestCase):
    def test_all_query_intents_reconstruct_prompt(self) -> None:
        expected = {
            "PerguntarIntent": "qual a capital do Brasil",
            "ComoIntent": "Como funciona um motor elétrico",
            "OQueIntent": "O que é fotossíntese",
            "PorQueIntent": "Por que o céu é azul",
            "QuemIntent": "Quem descobriu o Brasil",
            "QualIntent": "Qual a distância da Lua",
            "QuaisIntent": "Quais são os planetas",
            "QuantoIntent": "Quanto custa o dólar hoje",
            "QuandoIntent": "Quando termina o outono",
            "OndeIntent": "Onde fica Curitiba",
            "TraduzirIntent": "Traduza bom dia para inglês",
            "ResumirIntent": "Resuma a Revolução Industrial",
            "ExplicarIntent": "Explique a teoria da relatividade",
            "PesquisarIntent": "Pesquise a cotação do dólar hoje",
        }
        self.assertEqual(set(expected), set(INTENT_PREFIXES))

        samples = {
            "PerguntarIntent": "qual a capital do Brasil",
            "ComoIntent": "funciona um motor elétrico",
            "OQueIntent": "é fotossíntese",
            "PorQueIntent": "o céu é azul",
            "QuemIntent": "descobriu o Brasil",
            "QualIntent": "a distância da Lua",
            "QuaisIntent": "são os planetas",
            "QuantoIntent": "custa o dólar hoje",
            "QuandoIntent": "termina o outono",
            "OndeIntent": "fica Curitiba",
            "TraduzirIntent": "bom dia para inglês",
            "ResumirIntent": "a Revolução Industrial",
            "ExplicarIntent": "a teoria da relatividade",
            "PesquisarIntent": "a cotação do dólar hoje",
        }
        for intent_name, slot_value in samples.items():
            with self.subTest(intent=intent_name):
                self.assertEqual(
                    build_user_prompt(intent_name, slot_value),
                    expected[intent_name],
                )

    def test_avoids_duplicating_prefix_when_user_repeats_it(self) -> None:
        self.assertEqual(build_user_prompt("ComoIntent", "como fazer café"), "Como fazer café")
        self.assertEqual(build_user_prompt("OQueIntent", "o que é RNA"), "O que é RNA")

    def test_rejects_single_word_prefix_and_empty_or_non_query_intents(self) -> None:
        self.assertIsNone(build_user_prompt("ComoIntent", "como"))
        self.assertIsNone(build_user_prompt("OQueIntent", "o que"))
        self.assertFalse(is_query_intent("AMAZON.StopIntent"))
        self.assertIsNone(build_user_prompt("AMAZON.StopIntent", "qualquer coisa"))
        self.assertIsNone(build_user_prompt("ComoIntent", None))
        self.assertIsNone(build_user_prompt("ComoIntent", "   "))


if __name__ == "__main__":
    unittest.main()
