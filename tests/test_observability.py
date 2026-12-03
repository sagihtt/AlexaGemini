"""Testes de logging estruturado e mascaramento de segredos."""

from __future__ import annotations

import json
import logging
import unittest

import tests  # noqa: F401

from src.observability import JsonLogFormatter, redact_secrets


class ObservabilityTest(unittest.TestCase):
    def test_redact_secrets_masks_google_api_keys_jwts_and_sigv4(self) -> None:
        raw = (
            "Chaves AIzaSyD82910ABCDEFGH_1234567890 e "
            "AQ.Ab8RN6LJZRgUk5v2YcPda1dTXDwTiqwxy000000 "
            "Bearer secretBearerToken123 "
            "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ0ZXN0MTIzNDU2In0.c2lnbmF0dXJlMTIzNDU2 "
            "https://s3.amazonaws.com/x?X-Amz-Signature=deadbeef123&X-Amz-Expires=900"
        )
        masked = redact_secrets(raw)
        self.assertNotIn("AIzaSy", masked)
        self.assertNotIn("AQ.Ab8", masked)
        self.assertNotIn("secretBearerToken123", masked)
        self.assertNotIn("c2lnbmF0dXJlMTIzNDU2", masked)
        self.assertNotIn("deadbeef123", masked)
        self.assertEqual(masked.count("[REDACTED_API_KEY]"), 2)
        self.assertGreaterEqual(masked.count("[REDACTED_TOKEN]"), 3)

    def test_json_formatter_outputs_valid_json_with_extra_fields(self) -> None:
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            name="alexa_gemini.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="Chamada concluída com chave AIzaSySecretKey123456789012345",
            args=(),
            exc_info=None,
        )
        record.latency_ms = 340
        record.model_used = "gemini-4-hydrogen"

        serialized = formatter.format(record)
        parsed = json.loads(serialized)

        self.assertEqual(parsed["level"], "INFO")
        self.assertEqual(parsed["latency_ms"], 340)
        self.assertEqual(parsed["model_used"], "gemini-4-hydrogen")
        self.assertNotIn("AIzaSySecretKey", parsed["message"])
        self.assertIn("[REDACTED_API_KEY]", parsed["message"])


if __name__ == "__main__":
    unittest.main()
