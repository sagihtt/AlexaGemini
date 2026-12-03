"""Testes de sanitização de texto para fala TTS/SSML e cartões Alexa."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

import tests  # noqa: F401

from src.models import GroundingSource, PersonalizedMessage, SpeakerIdentity
from src.speech_formatter import (
    SFX_LAUNCH,
    apply_expressive_ssml,
    attach_sound_effect,
    build_audio_tag,
    format_for_alexa_speech,
    format_for_card,
    format_plain_for_speech,
    render_personalized_card,
    render_personalized_ssml,
    strip_markdown,
    truncate_smart,
    wrap_ssml_speak,
    wrap_ssml_voice,
)


class SpeechFormatterTest(unittest.TestCase):
    def test_strip_markdown_removes_code_blocks_links_flags_and_orphan_parens(self) -> None:
        raw = (
            "## Resumo 🚀 🇧🇷 ⏰\n"
            "> Nota importante\n"
            "- **Item 1:** Veja [este guia](https://example.com) (https://google.com).\n"
            "1. Use `python3` no terminal.\n"
            "```python\ndef segredo():\n    return 42\n```"
        )
        cleaned = strip_markdown(raw)
        self.assertNotIn("##", cleaned)
        self.assertNotIn("> ", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("🚀", cleaned)
        self.assertNotIn("🇧🇷", cleaned)
        self.assertNotIn("⏰", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("()", cleaned)
        self.assertNotIn("`", cleaned)
        self.assertNotIn("def segredo", cleaned)
        self.assertIn("Nota importante", cleaned)
        self.assertIn("Item 1: Veja este guia", cleaned)
        self.assertIn("Use python3 no terminal.", cleaned)

    def test_truncate_smart_prefers_sentence_boundary(self) -> None:
        text = (
            "Primeira frase completa. Segunda frase também cabe aqui. "
            "Terceira frase passa do limite."
        )
        truncated = truncate_smart(text, max_chars=58)
        self.assertEqual(truncated, "Primeira frase completa. Segunda frase também cabe aqui.")

    def test_truncate_smart_does_not_cut_inside_numbers_or_abbreviations(self) -> None:
        text = (
            "Primeira frase curta. "
            "O Dr. Silva informou que o pacote custa R$ 1.450,00 ou US$ 3.14 na versão v1.2 hoje "
            "e continua com mais detalhes longos depois."
        )
        truncated = truncate_smart(text, max_chars=95)
        self.assertNotEqual(truncated, "Primeira frase curta. O Dr.")
        self.assertFalse(truncated.endswith("R$ 1."))
        self.assertIn("R$ 1.450,00", truncated)
        self.assertTrue(truncated.endswith("."))

    def test_truncate_smart_falls_back_to_word_boundary(self) -> None:
        text = (
            "uma sequência muito longa de palavras contínuas "
            "sem nenhuma pontuação no meio do texto"
        )
        truncated = truncate_smart(text, max_chars=40)
        self.assertLessEqual(len(truncated), 40)
        self.assertTrue(truncated.endswith("."))
        self.assertFalse(truncated.endswith(" ."))

    def test_format_for_alexa_speech_escapes_xml_characters(self) -> None:
        speech = format_for_alexa_speech("A empresa A & B vende valores < 10 e > 2.")
        self.assertIn("&amp;", speech)
        self.assertIn("&lt;", speech)
        self.assertIn("&gt;", speech)

    def test_wrap_ssml_voice_and_speak_are_idempotent(self) -> None:
        wrapped = format_for_alexa_speech("A & B > C", voice_name="Ricardo")
        self.assertEqual(wrapped, '<voice name="Ricardo">A &amp; B &gt; C</voice>')
        self.assertEqual(wrap_ssml_voice(wrapped, "Ricardo"), wrapped)
        self.assertEqual(wrap_ssml_voice("Texto puro", ""), "Texto puro")

        with_speak = wrap_ssml_speak(wrapped)
        expected_speak = '<speak><voice name="Ricardo">A &amp; B &gt; C</voice></speak>'
        self.assertEqual(with_speak, expected_speak)
        self.assertEqual(wrap_ssml_speak(with_speak), with_speak)
        self.assertEqual(wrap_ssml_speak("   "), "")

        self.assertEqual(
            format_plain_for_speech("Oi <Thiago> & Alexa", voice_name="Ricardo"),
            '<voice name="Ricardo">Oi &lt;Thiago&gt; &amp; Alexa</voice>',
        )

    def test_render_personalized_ssml_nests_alexa_name_inside_voice_with_valid_xml(self) -> None:
        msg = PersonalizedMessage(
            "Opa, A & B chamou, precisa de algo, {name}?",
            "Opa, A & B chamou, precisa de algo?",
        )
        person_speaker = SpeakerIdentity(person_id="amzn1.ask.person.ABC123")
        ssml = render_personalized_ssml(msg, person_speaker, voice_name="Ricardo")

        self.assertEqual(
            ssml,
            '<voice name="Ricardo">Opa, A &amp; B chamou, precisa de algo, '
            '<alexa:name type="first" personId="amzn1.ask.person.ABC123"/>?</voice>',
        )
        xml_doc = f'<speak xmlns:alexa="https://developer.amazon.com/alexa">{ssml}</speak>'
        root = ET.fromstring(xml_doc)
        voice_el = root.find("voice")
        self.assertIsNotNone(voice_el)
        assert voice_el is not None
        self.assertEqual(voice_el.attrib["name"], "Ricardo")
        name_el = voice_el.find("{https://developer.amazon.com/alexa}name")
        self.assertIsNotNone(name_el)
        assert name_el is not None
        self.assertEqual(name_el.attrib["type"], "first")
        self.assertEqual(name_el.attrib["personId"], "amzn1.ask.person.ABC123")

        self.assertEqual(render_personalized_card(msg, person_speaker), msg.generic_text)

        named_speaker = SpeakerIdentity(display_name="Thiago")
        self.assertEqual(
            render_personalized_ssml(msg, named_speaker, voice_name="Ricardo"),
            '<voice name="Ricardo">Opa, A &amp; B chamou, precisa de algo, Thiago?</voice>',
        )
        self.assertEqual(
            render_personalized_card(msg, named_speaker),
            "Opa, A & B chamou, precisa de algo, Thiago?",
        )

        self.assertEqual(
            render_personalized_ssml(msg, None, voice_name="Ricardo"),
            '<voice name="Ricardo">Opa, A &amp; B chamou, precisa de algo?</voice>',
        )

    def test_apply_expressive_ssml_styles_questions_exclamations_and_numbers(self) -> None:
        styled = format_for_alexa_speech(
            "Opa! Tudo bem? O Dr. Silva pagou R$ 1.450,00.",
            voice_name="Camila",
            expressive=True,
        )
        expected = (
            '<voice name="Camila">'
            '<prosody pitch="+4%" rate="104%">Opa!</prosody>'
            '<break time="220ms"/>'
            '<prosody pitch="+3%" rate="101%">Tudo bem?</prosody>'
            '<break time="220ms"/>'
            "O Dr. Silva pagou R$ 1.450,00."
            "</voice>"
        )
        self.assertEqual(styled, expected)
        ET.fromstring(f"<speak>{styled}</speak>")

        styled_person = apply_expressive_ssml(
            'Cheguei! Tudo bem, <alexa:name type="first" personId="amzn1.ask.person.ABC"/>?'
        )
        self.assertIn('<prosody pitch="+4%" rate="104%">Cheguei!</prosody>', styled_person)
        expected_person_q = (
            '<prosody pitch="+3%" rate="101%">Tudo bem, '
            '<alexa:name type="first" personId="amzn1.ask.person.ABC"/>?</prosody>'
        )
        self.assertIn(expected_person_q, styled_person)
        ET.fromstring(
            '<speak xmlns:alexa="https://developer.amazon.com/alexa">'
            f'<voice name="Camila">{styled_person}</voice></speak>'
        )

        # Remove caracteres de controle proibidos no XML 1.0
        dirty_speech = format_for_alexa_speech("Texto\x07 limpo\x0b aqui.")
        self.assertEqual(dirty_speech, "Texto limpo aqui.")
        ET.fromstring(f"<speak>{dirty_speech}</speak>")

    def test_voice_pitch_and_attach_sound_effect_produce_valid_ssml(self) -> None:
        pitched_plain = format_for_alexa_speech(
            "Resposta direta. Tudo bem?",
            voice_name="",
            expressive=False,
            voice_pitch="-6%",
        )
        self.assertEqual(pitched_plain, '<prosody pitch="-6%">Resposta direta. Tudo bem?</prosody>')
        ET.fromstring(f"<speak>{pitched_plain}</speak>")

        pitched_expressive = format_for_alexa_speech(
            "Opa! Tudo bem? Segue a resposta.",
            voice_name="",
            expressive=True,
            voice_pitch="-8%",
        )
        self.assertEqual(
            pitched_expressive,
            '<prosody pitch="-8%" rate="104%">Opa!</prosody>'
            '<break time="220ms"/>'
            '<prosody pitch="-8%" rate="101%">Tudo bem?</prosody>'
            '<break time="220ms"/>'
            '<prosody pitch="-8%">Segue a resposta.</prosody>',
        )
        # Garante zero tags <prosody> aninhadas e XML válido
        root = ET.fromstring(f"<speak>{pitched_expressive}</speak>")
        for prosody_el in root.findall(".//prosody"):
            self.assertIsNone(prosody_el.find("prosody"))

        voiced_body = format_plain_for_speech("Cheguei.", voice_name="Camila")
        with_sfx = attach_sound_effect(voiced_body, prefix_sound=SFX_LAUNCH)
        self.assertEqual(
            with_sfx,
            f'<audio src="{SFX_LAUNCH}"/><voice name="Camila">Cheguei.</voice>',
        )
        sfx_root = ET.fromstring(f"<speak>{with_sfx}</speak>")
        self.assertEqual([child.tag for child in sfx_root], ["audio", "voice"])

        presigned = "https://s3.amazonaws.com/bucket/a.mp3?X-Amz-Algorithm=AWS4&X-Amz-Expires=60"
        audio_tag = build_audio_tag(presigned)
        self.assertIn("&amp;X-Amz-Expires=60", audio_tag)
        ET.fromstring(f"<speak>{audio_tag}</speak>")

    def test_format_for_card_preserves_tilde_and_snake_case_and_caps_max_chars(self) -> None:
        sources = [
            GroundingSource(title="Fonte 1", uri="https://a.example"),
            GroundingSource(title="Fonte 1 duplicada", uri="https://a.example"),
            GroundingSource(title="Fonte 2", uri="https://b.example"),
            GroundingSource(title="Fonte 3", uri="https://c.example"),
            GroundingSource(title="Fonte 4", uri="https://d.example"),
        ]
        card = format_for_card(
            "Texto **limpo** leva ~15 min usando GEMINI_API_KEY.\n\nSegundo parágrafo.",
            sources=sources,
        )
        self.assertIn("Texto limpo leva ~15 min usando GEMINI_API_KEY.", card)
        self.assertIn("Fontes:", card)
        self.assertIn("Fonte 1 (https://a.example)", card)
        self.assertIn("Fonte 3 (https://c.example)", card)
        self.assertNotIn("Fonte 4", card)

        long_card = format_for_card("x" * 500, sources=sources[:1], max_chars=200)
        self.assertLessEqual(len(long_card), 200)
        self.assertIn("Fontes:", long_card)


if __name__ == "__main__":
    unittest.main()
