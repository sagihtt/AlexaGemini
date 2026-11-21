"""Testes de carregamento e validação de configuração."""

from __future__ import annotations

import os
import sys
import types
import unittest
from unittest.mock import patch

import tests  # noqa: F401
from src.config import AppConfig
from src.exceptions import ConfigError


class AppConfigTest(unittest.TestCase):
    def test_defaults_with_valid_api_key(self) -> None:
        cfg = AppConfig.from_env({"GEMINI_API_KEY": "AIzaTestKey12345678901234567890"})
        self.assertEqual(cfg.model, "gemini-4-hydrogen")
        self.assertEqual(cfg.fallback_model, "gemini-3.1-flash-lite")
        self.assertEqual(cfg.thinking_level, "low")
        self.assertTrue(cfg.enable_google_search)
        self.assertEqual(cfg.max_output_tokens, 512)
        self.assertEqual(cfg.request_timeout_sec, 5.5)
        self.assertEqual(cfg.total_budget_sec, 6.8)
        self.assertEqual(cfg.voice_name, "Ricardo")
        self.assertEqual(cfg.user_name, "")
        self.assertTrue(cfg.use_alexa_profile_name)

    def test_loads_from_local_secrets_when_env_is_none_and_var_is_absent(self) -> None:
        fake_secrets = types.ModuleType("local_secrets")
        fake_secrets.GEMINI_API_KEY = "AIzaFromLocalSecrets12345678901234"  # type: ignore[attr-defined]
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.dict(sys.modules, {"local_secrets": fake_secrets}),
        ):
            cfg = AppConfig.from_env(None)
        self.assertEqual(cfg.api_key, "AIzaFromLocalSecrets12345678901234")

    def test_env_overrides(self) -> None:
        cfg = AppConfig.from_env(
            {
                "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                "GEMINI_MODEL": "gemini-3.8-flash",
                "GEMINI_FALLBACK_MODEL": "gemini-3.1-flash-lite",
                "GEMINI_THINKING_LEVEL": "MEDIUM",
                "GEMINI_ENABLE_GOOGLE_SEARCH": "false",
                "GEMINI_TEMPERATURE": "0.4",
                "GEMINI_MAX_OUTPUT_TOKENS": "768",
                "GEMINI_REQUEST_TIMEOUT_SEC": "4.5",
                "GEMINI_TOTAL_BUDGET_SEC": "7.0",
                "ALEXA_MAX_HISTORY_TURNS": "8",
                "ALEXA_MAX_SESSION_BYTES": "10000",
                "ALEXA_MAX_SPEECH_CHARS": "500",
                "ALEXA_ENABLE_PROGRESSIVE_RESPONSE": "true",
                "ALEXA_VOICE_NAME": "Vitoria",
                "ALEXA_USER_NAME": "Thiago",
                "ALEXA_USE_PROFILE_NAME": "false",
                "LOG_LEVEL": "debug",
            }
        )
        self.assertEqual(cfg.model, "gemini-3.8-flash")
        self.assertEqual(cfg.thinking_level, "medium")
        self.assertFalse(cfg.enable_google_search)
        self.assertEqual(cfg.temperature, 0.4)
        self.assertEqual(cfg.max_output_tokens, 768)
        self.assertTrue(cfg.enable_progressive_response)
        self.assertEqual(cfg.voice_name, "Vitoria")
        self.assertEqual(cfg.user_name, "Thiago")
        self.assertFalse(cfg.use_alexa_profile_name)
        self.assertEqual(cfg.log_level, "DEBUG")

    def test_accepts_empty_voice_and_rejects_unsupported_voice_name(self) -> None:
        cfg = AppConfig.from_env(
            {
                "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                "ALEXA_VOICE_NAME": "",
            }
        )
        self.assertEqual(cfg.voice_name, "")

        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "ALEXA_VOICE_NAME": "Thiago",
                }
            )

    def test_rejects_missing_or_placeholder_api_key(self) -> None:
        with self.assertRaises(ConfigError):
            AppConfig.from_env({})
        with self.assertRaises(ConfigError):
            AppConfig.from_env({"GEMINI_API_KEY": "COLE_SUA_CHAVE_AQUI"})

    def test_rejects_minimal_thinking_on_38_flash_and_gemini_4(self) -> None:
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_MODEL": "gemini-3.8-flash",
                    "GEMINI_THINKING_LEVEL": "minimal",
                }
            )
        with self.assertRaises(ConfigError):
            AppConfig.from_env(
                {
                    "GEMINI_API_KEY": "AIzaTestKey12345678901234567890",
                    "GEMINI_MODEL": "gemini-4-hydrogen",
                    "GEMINI_THINKING_LEVEL": "minimal",
                }
            )

    def test_rejects_timeouts_above_alexa_limit(self) -> None:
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
                    "GEMINI_REQUEST_TIMEOUT_SEC": "6.5",
                    "GEMINI_TOTAL_BUDGET_SEC": "6.0",
                }
            )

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
