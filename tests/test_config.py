"""Testes de carregamento e validação de configuração."""

from __future__ import annotations

import os
import sys
import types
import unittest
from unittest.mock import patch

import tests  # noqa: F401

from src.config import AppConfig, parse_person_profiles
from src.exceptions import ConfigError


class AppConfigTest(unittest.TestCase):
    def test_defaults_with_valid_api_key(self) -> None:
        cfg = AppConfig.from_env({"GEMINI_API_KEY": "  AIzaTestKey12345678901234567890  "})
        self.assertEqual(cfg.api_key, "AIzaTestKey12345678901234567890")
        self.assertEqual(cfg.model, "gemini-4-hydrogen")
        self.assertEqual(cfg.fallback_model, "gemini-3.1-flash-lite")
        self.assertEqual(cfg.thinking_level, "low")
        self.assertTrue(cfg.enable_google_search)
        self.assertEqual(cfg.max_output_tokens, 1024)
        self.assertEqual(cfg.request_timeout_sec, 4.8)
        self.assertEqual(cfg.total_budget_sec, 7.2)
        self.assertEqual(cfg.min_fallback_budget_sec, 1.6)
        self.assertEqual(cfg.voice_name, "")
        self.assertEqual(cfg.voice_pitch, "")
        self.assertTrue(cfg.enable_expressive_ssml)
        self.assertTrue(cfg.enable_sound_effects)
        self.assertFalse(cfg.google_tts_enabled)
        self.assertEqual(cfg.google_tts_voice, "pt-BR-Neural2-B")
        self.assertEqual(cfg.google_tts_speaking_rate, 1.03)
        self.assertEqual(cfg.google_tts_timeout_sec, 2.4)
        self.assertEqual(cfg.google_tts_min_budget_sec, 1.6)
        self.assertEqual(cfg.s3_persistence_region, "us-east-1")
        self.assertEqual(cfg.user_name, "")
        self.assertEqual(cfg.person_profiles, ())
        self.assertTrue(cfg.use_alexa_profile_name)
        self.assertEqual(cfg.alexa_skill_id, "")

    def test_loads_from_local_secrets_when_env_is_none_and_var_is_absent(self) -> None:
        fake_secrets = types.ModuleType("local_secrets")
        fake_secrets.GEMINI_API_KEY = "AIzaFromLocalSecrets12345678901234"  # type: ignore[attr-defined]
        fake_secrets.GOOGLE_TTS_ENABLED = True  # type: ignore[attr-defined]
        fake_secrets.GOOGLE_TTS_VOICE = "pt-BR-Chirp3-HD-Alnilam"  # type: ignore[attr-defined]
        fake_secrets.PERSON_PROFILES = {  # type: ignore[attr-defined]
            "amzn1.ask.person.ABC123": "Thiago: respostas diretas"
        }
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.dict(sys.modules, {"local_secrets": fake_secrets}),
        ):
            cfg = AppConfig.from_env(None)
        self.assertEqual(cfg.api_key, "AIzaFromLocalSecrets12345678901234")
        self.assertTrue(cfg.google_tts_enabled)
        self.assertEqual(cfg.google_tts_voice, "pt-BR-Chirp3-HD-Alnilam")
        self.assertEqual(
            cfg.get_person_profile_raw("amzn1.ask.person.ABC123"),
            "Thiago: respostas diretas",
        )

    def test_env_overrides_and_normalizes_models_prefix_and_voice_case(self) -> None:
        cfg = AppConfig.from_env(
            {
                "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                "GEMINI_MODEL": "models/gemini-3.8-flash",
                "GEMINI_FALLBACK_MODEL": "models/gemini-3.1-flash-lite",
                "GEMINI_THINKING_LEVEL": "MEDIUM",
                "GEMINI_ENABLE_GOOGLE_SEARCH": "false",
                "GEMINI_TEMPERATURE": "0.4",
                "GEMINI_MAX_OUTPUT_TOKENS": "768",
                "GEMINI_REQUEST_TIMEOUT_SEC": "4.5",
                "GEMINI_TOTAL_BUDGET_SEC": "7.0",
                "GEMINI_MIN_FALLBACK_BUDGET_SEC": "1.9",
                "ALEXA_MAX_HISTORY_TURNS": "8",
                "ALEXA_MAX_SESSION_BYTES": "10000",
                "ALEXA_MAX_SPEECH_CHARS": "500",
                "ALEXA_ENABLE_PROGRESSIVE_RESPONSE": "true",
                "ALEXA_EXPRESSIVE_SSML": "false",
                "ALEXA_ENABLE_SOUND_EFFECTS": "false",
                "ALEXA_VOICE_NAME": "vitoria",
                "ALEXA_VOICE_PITCH": " -6% ",
                "GOOGLE_TTS_ENABLED": "true",
                "GOOGLE_TTS_VOICE": "pt-BR-Chirp3-HD-Orus",
                "GOOGLE_TTS_SPEAKING_RATE": "1.1",
                "S3_PERSISTENCE_BUCKET": "demo-bucket",
                "ALEXA_USER_NAME": "Thiago",
                "ALEXA_PERSON_PROFILES": "amzn1.ask.person.P1=Thiago;amzn1.ask.person.P2=Ana:curta",
                "ALEXA_USE_PROFILE_NAME": "false",
                "ALEXA_SKILL_ID": "amzn1.ask.skill.1234-abcd",
                "LOG_LEVEL": "debug",
            }
        )
        self.assertEqual(cfg.model, "gemini-3.8-flash")
        self.assertEqual(cfg.fallback_model, "gemini-3.1-flash-lite")
        self.assertEqual(cfg.thinking_level, "medium")
        self.assertFalse(cfg.enable_google_search)
        self.assertEqual(cfg.temperature, 0.4)
        self.assertEqual(cfg.max_output_tokens, 768)
        self.assertEqual(cfg.min_fallback_budget_sec, 1.9)
        self.assertTrue(cfg.enable_progressive_response)
        self.assertFalse(cfg.enable_expressive_ssml)
        self.assertFalse(cfg.enable_sound_effects)
        self.assertEqual(cfg.voice_name, "Vitoria")
        self.assertEqual(cfg.voice_pitch, "-6%")
        self.assertTrue(cfg.google_tts_enabled)
        self.assertEqual(cfg.google_tts_voice, "pt-BR-Chirp3-HD-Orus")
        self.assertEqual(cfg.google_tts_speaking_rate, 1.1)
        self.assertEqual(cfg.s3_persistence_bucket, "demo-bucket")
        self.assertEqual(cfg.user_name, "Thiago")
        self.assertEqual(cfg.get_person_profile_raw("amzn1.ask.person.P2"), "Ana:curta")
        self.assertFalse(cfg.use_alexa_profile_name)
        self.assertEqual(cfg.alexa_skill_id, "amzn1.ask.skill.1234-abcd")
        self.assertEqual(cfg.log_level, "DEBUG")

    def test_accepts_empty_voice_and_rejects_unsupported_voice_skill_id_or_log_level(self) -> None:
        cfg = AppConfig.from_env(
            {
                "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                "ALEXA_VOICE_NAME": "",
            }
        )
        self.assertEqual(cfg.voice_name, "")

        for bad_env in (
            {"ALEXA_VOICE_NAME": "Thiago"},
            {"ALEXA_VOICE_PITCH": "muito_alto"},
            {"ALEXA_VOICE_PITCH": "+120%"},
            {"GOOGLE_TTS_VOICE": "voz invalida"},
            {"GOOGLE_TTS_SPEAKING_RATE": "3.0"},
            {"GOOGLE_TTS_TIMEOUT_SEC": "9.0"},
            {"ALEXA_SKILL_ID": "id-invalido"},
            {"LOG_LEVEL": "VERBOSE"},
            {"GEMINI_MODEL": "gemini/../../bad"},
        ):
            with self.subTest(bad_env=bad_env), self.assertRaises(ConfigError):
                AppConfig.from_env(
                    {"GEMINI_API_KEY": "AIzaTestKey12345678901234567890", **bad_env}
                )

    def test_rejects_malformed_person_profiles(self) -> None:
        with self.assertRaises(ConfigError):
            parse_person_profiles("sem_igual")
        with self.assertRaises(ConfigError):
            parse_person_profiles("bad<id>=Thiago")
        with self.assertRaises(ConfigError):
            parse_person_profiles("amzn1.ask.person.OK123=   ")

    def test_rejects_missing_or_placeholder_api_key(self) -> None:
        with self.assertRaises(ConfigError):
            AppConfig.from_env({})
        with self.assertRaises(ConfigError):
            AppConfig.from_env({"GEMINI_API_KEY": "COLE_SUA_CHAVE_AQUI"})

    def test_rejects_minimal_thinking_on_38_flash_and_gemini_4(self) -> None:
        for model in ("gemini-3.8-flash", "gemini-4-hydrogen"):
            with self.assertRaises(ConfigError):
                AppConfig.from_env(
                    {
                        "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                        "GEMINI_MODEL": model,
                        "GEMINI_THINKING_LEVEL": "minimal",
                    }
                )

    def test_rejects_timeouts_above_alexa_limit_or_starving_fallback(self) -> None:
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_TOTAL_BUDGET_SEC": "8.0",
                }
            )
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_REQUEST_TIMEOUT_SEC": "5.5",
                    "GEMINI_TOTAL_BUDGET_SEC": "6.8",
                    "GEMINI_MIN_FALLBACK_BUDGET_SEC": "1.8",
                }
            )
        # Se fallback_model estiver desativado, permite usar todo o orçamento na primária
        cfg_no_fb = AppConfig.from_env(
            {
                "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                "GEMINI_FALLBACK_MODEL": "",
                "GEMINI_REQUEST_TIMEOUT_SEC": "6.5",
                "GEMINI_TOTAL_BUDGET_SEC": "6.8",
            }
        )
        self.assertEqual(cfg_no_fb.fallback_model, "")

    def test_rejects_invalid_numeric_and_boolean_values(self) -> None:
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_ENABLE_GOOGLE_SEARCH": "talvez",
                }
            )
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_TEMPERATURE": "2.5",
                }
            )
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_MAX_OUTPUT_TOKENS": "16",
                }
            )


if __name__ == "__main__":
    unittest.main()
