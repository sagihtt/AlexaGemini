"""Testes de reconstrução de perguntas a partir dos intents da Alexa."""

from __future__ import annotations

import unittest

import tests  # noqa: F401

from src.intent_parser import (
    INTENT_PREFIXES,
    build_user_prompt,
    extract_memory_command,
    is_deep_query,
    is_natural_farewell,
    is_query_intent,
)


class IntentParserTest(unittest.TestCase):
    def test_all_query_intents_reconstruct_prompt(self) -> None:
        expected = {
            "ConversaLivreIntent": "tudo bem?",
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
            "ConversaLivreIntent": "tudo bem?",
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

    def test_avoids_duplicating_prefix_across_conjugations_and_infinitives(self) -> None:
        self.assertEqual(build_user_prompt("ComoIntent", "como fazer café"), "Como fazer café")
        self.assertEqual(build_user_prompt("OQueIntent", "o que é RNA"), "O que é RNA")
        self.assertEqual(build_user_prompt("ExplicarIntent", "explica o motor"), "Explique o motor")
        self.assertEqual(
            build_user_prompt("ResumirIntent", "resumir a história do Brasil"),
            "Resuma a história do Brasil",
        )
        self.assertEqual(
            build_user_prompt("TraduzirIntent", "traduzir obrigado"),
            "Traduza obrigado",
        )
        self.assertEqual(
            build_user_prompt("PesquisarIntent", "buscar preço do ouro"),
            "Pesquise preço do ouro",
        )

    def test_rejects_single_word_prefix_and_empty_or_non_query_intents(self) -> None:
        self.assertIsNone(build_user_prompt("ComoIntent", "como"))
        self.assertIsNone(build_user_prompt("OQueIntent", "o que"))
        self.assertIsNone(build_user_prompt("ExplicarIntent", "explica"))
        self.assertIsNone(build_user_prompt("ResumirIntent", "resumir"))
        self.assertIsNone(build_user_prompt("PesquisarIntent", "busca"))
        self.assertFalse(is_query_intent("AMAZON.StopIntent"))
        self.assertIsNone(build_user_prompt("AMAZON.StopIntent", "qualquer coisa"))
        self.assertIsNone(build_user_prompt("ComoIntent", None))
        self.assertIsNone(build_user_prompt("ComoIntent", "   "))

    def test_detects_natural_farewells_memory_commands_and_deep_queries(self) -> None:
        self.assertTrue(is_natural_farewell("Valeu, era só isso!"))
        self.assertTrue(is_natural_farewell("Não, obrigado."))
        self.assertFalse(is_natural_farewell("Qual é a previsão do tempo?"))

        self.assertEqual(
            extract_memory_command("Lembra que minha prova de redes é sexta."),
            ("save_fact", "minha prova de redes é sexta"),
        )
        self.assertEqual(
            extract_memory_command("O que você lembra sobre mim?"),
            ("list_facts", ""),
        )
        self.assertEqual(
            extract_memory_command("Apagar minha memória permanente"),
            ("clear_facts", ""),
        )
        self.assertIsNone(extract_memory_command("Lembra como faz arroz?"))

        self.assertTrue(is_deep_query("Me explica passo a passo como funciona o TCP"))
        self.assertTrue(is_deep_query("Compara gasolina e etanol hoje"))
        self.assertFalse(is_deep_query("Que horas são?"))


if __name__ == "__main__":
    unittest.main()
