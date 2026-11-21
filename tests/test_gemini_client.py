"""Testes do cliente REST do Gemini com foco em orçamento de tempo e fallback."""

from __future__ import annotations

import json
import unittest
from typing import Any

import tests  # noqa: F401
from src.config import AppConfig
from src.exceptions import (
    GeminiAuthError,
    GeminiBlockedError,
    GeminiRateLimitError,
    GeminiTimeoutError,
)
from src.gemini_client import GeminiClient, HttpResponse
from src.models import Turn


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeTransport:
    def __init__(self, outcomes: list[HttpResponse | Exception], clock: FakeClock) -> None:
        self.outcomes = list(outcomes)
        self.clock = clock
        self.calls: list[dict[str, Any]] = []

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_sec: float,
    ) -> HttpResponse:
        self.calls.append(
            {
                "url": url,
                "headers": headers,
                "payload": payload,
                "timeout_sec": timeout_sec,
            }
        )
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, tuple):
            delay, result = outcome
            self.clock.advance(delay)
            if isinstance(result, Exception):
                raise result
            return result
        self.clock.advance(0.4)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _make_config(**overrides: Any) -> AppConfig:
    params: dict[str, Any] = {
        "api_key": "AIzaTestKey12345678901234567890",
        "model": "gemini-4-hydrogen",
        "fallback_model": "gemini-3.1-flash-lite",
        "thinking_level": "low",
        "enable_google_search": True,
        "request_timeout_sec": 5.5,
        "total_budget_sec": 6.8,
        "min_fallback_budget_sec": 1.8,
    }
    params.update(overrides)
    return AppConfig(**params)


class GeminiClientTest(unittest.TestCase):
    def test_sends_expected_payload_strips_thought_parts_and_extracts_sources(self) -> None:
        clock = FakeClock()
        ok_body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"text": "Pensamento interno que não deve ser falado", "thought": True},
                            {"text": "A previsão indica sol hoje."},
                        ]
                    },
                    "groundingMetadata": {
                        "groundingChunks": [
                            {"web": {"title": "INMET", "uri": "https://portal.inmet.gov.br"}}
                        ]
                    },
                }
            ],
            "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 12},
        }
        transport = FakeTransport([HttpResponse(200, json.dumps(ok_body))], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        reply = client.generate_reply("Vai chover hoje?", [Turn("user", "Oi"), Turn("model", "Olá")])

        self.assertEqual(reply.text, "A previsão indica sol hoje.")
        self.assertEqual(reply.model_used, "gemini-4-hydrogen")
        self.assertFalse(reply.fallback_used)
        self.assertEqual(len(reply.sources), 1)
        self.assertEqual(reply.sources[0].title, "INMET")
        self.assertEqual(reply.prompt_tokens, 30)
        self.assertEqual(reply.output_tokens, 12)

        call = transport.calls[0]
        self.assertEqual(
            call["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent",
        )
        self.assertNotIn("key=", call["url"])
        self.assertEqual(call["headers"]["x-goog-api-key"], "AIzaTestKey12345678901234567890")
        self.assertEqual(
            call["payload"]["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "low"},
        )
        self.assertEqual(call["payload"]["tools"], [{"google_search": {}}])
        self.assertEqual(len(call["payload"]["contents"]), 3)

    def test_triggers_fallback_on_rate_limit_when_budget_allows(self) -> None:
        clock = FakeClock()
        fallback_body = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "Resposta rápida."}]}}]
        }
        transport = FakeTransport(
            [
                (1.0, HttpResponse(429, '{"error": {"message": "Quota exceeded"}}')),
                (0.5, HttpResponse(200, json.dumps(fallback_body))),
            ],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        reply = client.generate_reply("Quem venceu o jogo?", [])

        self.assertTrue(reply.fallback_used)
        self.assertEqual(reply.model_used, "gemini-3.1-flash-lite")
        self.assertEqual(reply.text, "Resposta rápida.")
        self.assertEqual(len(transport.calls), 2)

        fallback_payload = transport.calls[1]["payload"]
        self.assertNotIn("thinkingConfig", fallback_payload["generationConfig"])
        self.assertNotIn("tools", fallback_payload)

    def test_skips_fallback_when_remaining_budget_is_too_low(self) -> None:
        clock = FakeClock()
        transport = FakeTransport(
            [(5.4, GeminiTimeoutError("Timeout primário"))],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        with self.assertRaises(GeminiTimeoutError):
            client.generate_reply("Pergunta lenta", [])

        self.assertEqual(len(transport.calls), 1)

    def test_does_not_fallback_on_auth_error(self) -> None:
        clock = FakeClock()
        transport = FakeTransport(
            [HttpResponse(403, '{"error": {"message": "API key invalid"}}')],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        with self.assertRaises(GeminiAuthError):
            client.generate_reply("Oi", [])

        self.assertEqual(len(transport.calls), 1)

    def test_raises_rate_limit_if_both_primary_and_fallback_fail_with_429(self) -> None:
        clock = FakeClock()
        transport = FakeTransport(
            [
                (0.5, HttpResponse(429, '{"error": {"message": "429 primary"}}')),
                (0.5, HttpResponse(429, '{"error": {"message": "429 fallback"}}')),
            ],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        with self.assertRaises(GeminiRateLimitError):
            client.generate_reply("Oi", [])

    def test_raises_blocked_error_on_safety_finish_reason(self) -> None:
        clock = FakeClock()
        blocked = {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}
        transport = FakeTransport([HttpResponse(200, json.dumps(blocked))], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock)

        with self.assertRaises(GeminiBlockedError):
            client.generate_reply("Algo bloqueado", [])

        self.assertEqual(len(transport.calls), 1)


if __name__ == "__main__":
    unittest.main()
