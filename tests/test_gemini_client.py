"""Testes do cliente REST do Gemini, transporte urllib, orçamento de tempo e fallback."""

from __future__ import annotations

import http.client
import http.server
import io
import json
import socket
import ssl
import threading
import time
import unittest
import urllib.error
from datetime import datetime
from email.message import Message
from typing import Any
from unittest.mock import patch

import tests  # noqa: F401

from src.config import AppConfig
from src.exceptions import (
    GeminiAuthError,
    GeminiBlockedError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from src.gemini_client import (
    BRAZIL_TZ,
    GeminiClient,
    HttpResponse,
    PooledHttpTransport,
    UrllibHttpTransport,
)
from src.models import Turn


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeTransport:
    def __init__(self, outcomes: list[Any], clock: FakeClock) -> None:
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


def _fixed_now() -> datetime:
    return datetime(2026, 11, 21, 17, 45, tzinfo=BRAZIL_TZ)


def _make_config(**overrides: Any) -> AppConfig:
    params: dict[str, Any] = {
        "api_key": "AIzaTestKey12345678901234567890",
        "model": "gemini-4-hydrogen",
        "fallback_model": "gemini-3.1-flash-lite",
        "thinking_level": "low",
        "enable_google_search": True,
        "request_timeout_sec": 4.8,
        "total_budget_sec": 7.2,
        "min_fallback_budget_sec": 1.6,
    }
    params.update(overrides)
    return AppConfig(**params)


class _DummyUrlopenResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _DummyUrlopenResponse:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        return None


class UrllibHttpTransportTest(unittest.TestCase):
    def test_post_json_returns_http_response_on_200(self) -> None:
        transport = UrllibHttpTransport()
        with patch(
            "urllib.request.urlopen",
            return_value=_DummyUrlopenResponse(200, '{"ok": true}'),
        ):
            res = transport.post_json("https://example.com", {"X": "1"}, {"a": 1}, 3.0)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.body, '{"ok": true}')

    def test_post_json_captures_http_error_before_url_error(self) -> None:
        transport = UrllibHttpTransport()
        http_err = urllib.error.HTTPError(
            url="https://example.com",
            code=429,
            msg="Too Many Requests",
            hdrs=Message(),
            fp=io.BytesIO(b'{"error": {"message": "Quota"}}'),
        )
        with patch("urllib.request.urlopen", side_effect=http_err):
            res = transport.post_json("https://example.com", {}, {}, 3.0)
        self.assertEqual(res.status_code, 429)
        self.assertIn("Quota", res.body)

    def test_post_json_maps_timeouts_and_network_errors(self) -> None:
        transport = UrllibHttpTransport()
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(GeminiTimeoutError):
                transport.post_json("https://example.com", {}, {}, 3.0)

        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError(TimeoutError("nested timeout")),
        ):
            with self.assertRaises(GeminiTimeoutError):
                transport.post_json("https://example.com", {}, {}, 3.0)

        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("DNS lookup failed"),
        ):
            with self.assertRaises(GeminiServiceError) as ctx:
                transport.post_json("https://example.com", {}, {}, 3.0)
            self.assertTrue(ctx.exception.retryable)

    def test_post_json_maps_python38_socket_timeout_ssl_and_http_errors(self) -> None:
        transport = UrllibHttpTransport()

        class LegacySocketTimeout(OSError):
            """Emula socket.timeout no Python 3.8 (não herda de TimeoutError)."""

        with patch.object(socket, "timeout", LegacySocketTimeout), patch(
            "urllib.request.urlopen",
            side_effect=LegacySocketTimeout("read timed out"),
        ):
            with self.assertRaises(GeminiTimeoutError):
                transport.post_json("https://example.com", {}, {}, 3.0)

        with patch(
            "urllib.request.urlopen",
            side_effect=ssl.SSLError("The read operation timed out"),
        ):
            with self.assertRaises(GeminiTimeoutError):
                transport.post_json("https://example.com", {}, {}, 3.0)

        with patch(
            "urllib.request.urlopen",
            side_effect=http.client.IncompleteRead(b"partial"),
        ):
            with self.assertRaises(GeminiServiceError) as ctx:
                transport.post_json("https://example.com", {}, {}, 3.0)
            self.assertTrue(ctx.exception.retryable)

    def test_pooled_http_transport_maps_responses_and_errors(self) -> None:
        import urllib3

        class DummyPool:
            def __init__(self, outcome: Any) -> None:
                self.outcome = outcome

            def request(self, *args: Any, **kwargs: Any) -> Any:
                if isinstance(self.outcome, Exception):
                    raise self.outcome
                return self.outcome

        class DummyResp:
            status = 200
            data = b'{"pooled": true}'

        ok_res = PooledHttpTransport(pool_manager=DummyPool(DummyResp())).post_json(
            "https://example.com",
            {"X": "1"},
            {"a": 1},
            2.0,
        )
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(ok_res.body, '{"pooled": true}')

        timeout_transport = PooledHttpTransport(
            pool_manager=DummyPool(urllib3.exceptions.ReadTimeoutError(None, "u", "timeout"))  # type: ignore[arg-type]
        )
        with self.assertRaises(GeminiTimeoutError):
            timeout_transport.post_json("https://example.com", {}, {}, 1.0)

        net_transport = PooledHttpTransport(
            pool_manager=DummyPool(urllib3.exceptions.ProtocolError("Connection reset"))
        )
        with self.assertRaises(GeminiServiceError) as ctx:
            net_transport.post_json("https://example.com", {}, {}, 1.0)
        self.assertTrue(ctx.exception.retryable)


class GeminiClientTest(unittest.TestCase):
    def test_sends_payload_with_date_speaker_profile_and_extracts_thoughts_tokens(self) -> None:
        clock = FakeClock()
        ok_body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"text": "Pensamento interno oculto", "thought": True},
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
            "usageMetadata": {
                "promptTokenCount": 30,
                "candidatesTokenCount": 12,
                "thoughtsTokenCount": 25,
            },
        }
        transport = FakeTransport([HttpResponse(200, json.dumps(ok_body))], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        reply = client.generate_reply(
            "Vai chover hoje?",
            [Turn("user", "Oi"), Turn("model", "Olá")],
            speaker_name="Thiago",
            speaker_note="prefere respostas objetivas",
        )

        self.assertEqual(reply.text, "A previsão indica sol hoje.")
        self.assertEqual(reply.model_used, "gemini-4-hydrogen")
        self.assertFalse(reply.fallback_used)
        self.assertEqual(reply.finish_reason, "STOP")
        self.assertEqual(len(reply.sources), 1)
        self.assertEqual(reply.sources[0].title, "INMET")
        self.assertEqual(reply.prompt_tokens, 30)
        self.assertEqual(reply.output_tokens, 12)
        self.assertEqual(reply.thoughts_tokens, 25)

        call = transport.calls[0]
        self.assertEqual(
            call["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent",
        )
        self.assertNotIn("key=", call["url"])
        self.assertEqual(call["headers"]["x-goog-api-key"], "AIzaTestKey12345678901234567890")
        sys_text = call["payload"]["system_instruction"]["parts"][0]["text"]
        self.assertIn(
            "Agora em Brasília (UTC-3): sábado, 2026-11-21, 17:45 (tarde).",
            sys_text,
        )
        self.assertIn("Você está conversando com Thiago.", sys_text)
        self.assertIn("Contexto do perfil de quem fala: prefere respostas objetivas.", sys_text)
        self.assertEqual(
            call["payload"]["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "low"},
        )
        self.assertEqual(call["payload"]["tools"], [{"google_search": {}}])
        self.assertEqual(len(call["payload"]["contents"]), 3)

    def test_deep_mode_upgrades_thinking_to_medium_and_injects_speaker_facts(self) -> None:
        clock = FakeClock()
        ok_body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": "Explicação passo a passo."}]},
                }
            ]
        }
        transport = FakeTransport([HttpResponse(200, json.dumps(ok_body))], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        client.generate_reply(
            "Explica passo a passo redes TCP",
            [],
            speaker_facts=("estuda à noite", "faz faculdade no IESB"),
            deep_mode=True,
        )
        call = transport.calls[0]
        self.assertEqual(
            call["payload"]["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "medium"},
        )
        sys_text = call["payload"]["system_instruction"]["parts"][0]["text"]
        self.assertIn("Pedido de aprofundamento:", sys_text)
        self.assertIn(
            "Memória permanente sobre quem fala: estuda à noite; faz faculdade no IESB.",
            sys_text,
        )

    def test_triggers_fallback_on_primary_timeout_under_default_budget(self) -> None:
        clock = FakeClock()
        fallback_body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": "Salvo pelo fallback."}]},
                }
            ]
        }
        transport = FakeTransport(
            [
                (5.0, GeminiTimeoutError("Timeout primário com 200ms de handshake TLS")),
                (0.7, HttpResponse(200, json.dumps(fallback_body))),
            ],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        reply = client.generate_reply("Explique um motor elétrico", [])

        self.assertTrue(reply.fallback_used)
        self.assertEqual(reply.model_used, "gemini-3.1-flash-lite")
        self.assertEqual(reply.text, "Salvo pelo fallback.")
        self.assertAlmostEqual(transport.calls[1]["timeout_sec"], 2.2, places=2)

    def test_triggers_fallback_on_rate_limit_or_400_parameter_rejection(self) -> None:
        clock = FakeClock()
        fallback_body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": "Resposta rápida."}]},
                }
            ]
        }
        transport = FakeTransport(
            [
                (0.4, HttpResponse(400, '{"error": {"message": "thinkingConfig unsupported"}}')),
                (0.4, HttpResponse(200, json.dumps(fallback_body))),
            ],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        reply = client.generate_reply("Quem venceu o jogo?", [])

        self.assertTrue(reply.fallback_used)
        self.assertEqual(reply.model_used, "gemini-3.1-flash-lite")
        self.assertEqual(reply.text, "Resposta rápida.")
        self.assertEqual(len(transport.calls), 2)

        fallback_payload = transport.calls[1]["payload"]
        self.assertNotIn("thinkingConfig", fallback_payload["generationConfig"])
        self.assertNotIn("tools", fallback_payload)

    def test_deducts_pre_elapsed_request_started_at_from_deadline_budget(self) -> None:
        clock = FakeClock(initial=100.0)
        # Simula 5.8s já gastos antes; restam 1.4s (< 1.6s)
        started_at = 94.2
        transport = FakeTransport(
            [(0.2, HttpResponse(503, '{"error": {"message": "Unavailable"}}'))],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        with self.assertRaises(GeminiServiceError):
            client.generate_reply("Oi", [], request_started_at=started_at)

        self.assertEqual(len(transport.calls), 1)
        self.assertAlmostEqual(transport.calls[0]["timeout_sec"], 1.4, places=2)

    def test_skips_fallback_when_remaining_budget_is_too_low(self) -> None:
        clock = FakeClock()
        transport = FakeTransport(
            [(5.8, GeminiTimeoutError("Timeout após atraso de rede"))],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        with self.assertRaises(GeminiTimeoutError):
            client.generate_reply("Pergunta lenta", [])

        self.assertEqual(len(transport.calls), 1)

    def test_does_not_fallback_on_auth_error(self) -> None:
        clock = FakeClock()
        transport = FakeTransport(
            [HttpResponse(403, '{"error": {"message": "API key invalid"}}')],
            clock,
        )
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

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
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        with self.assertRaises(GeminiRateLimitError):
            client.generate_reply("Oi", [])

    def test_raises_blocked_error_on_safety_and_includes_finish_reason_on_max_tokens(self) -> None:
        clock = FakeClock()
        blocked = {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}
        transport = FakeTransport([HttpResponse(200, json.dumps(blocked))], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        with self.assertRaises(GeminiBlockedError):
            client.generate_reply("Algo bloqueado", [])

        max_tokens_empty = {
            "candidates": [
                {
                    "finishReason": "MAX_TOKENS",
                    "content": {"parts": [{"text": "só pensamento", "thought": True}]},
                }
            ]
        }
        transport2 = FakeTransport([HttpResponse(200, json.dumps(max_tokens_empty))], clock)
        client2 = GeminiClient(
            _make_config(fallback_model=""),
            transport=transport2,
            clock=clock,
            now_fn=_fixed_now,
        )
        with self.assertRaises(GeminiServiceError) as ctx:
            client2.generate_reply("Pergunta complexa", [])
        self.assertIn("MAX_TOKENS", str(ctx.exception))

    def test_aborts_immediately_when_budget_already_exhausted_before_call(self) -> None:
        clock = FakeClock(initial=100.0)
        transport = FakeTransport([], clock)
        client = GeminiClient(_make_config(), transport=transport, clock=clock, now_fn=_fixed_now)

        with self.assertRaises(GeminiTimeoutError):
            client.generate_reply("Oi", [], request_started_at=92.75)
        self.assertEqual(len(transport.calls), 0)


class RealLoopbackLatencyTest(unittest.TestCase):
    def test_real_socket_timeout_cuts_stalled_primary_and_completes_fallback_in_time(self) -> None:
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                if "gemini-4-hydrogen" in self.path:
                    time.sleep(1.5)
                payload = {
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": "Resposta real via fallback."}]},
                        }
                    ]
                }
                encoded = json.dumps(payload).encode("utf-8")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                except OSError:
                    pass

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = _make_config(
                request_timeout_sec=1.0,
                min_fallback_budget_sec=0.5,
                total_budget_sec=2.2,
            )
            with patch("src.gemini_client.GEMINI_API_BASE_URL", f"http://127.0.0.1:{port}"):
                client = GeminiClient(cfg, now_fn=_fixed_now)
                t0 = time.monotonic()
                reply = client.generate_reply("Teste real de socket", [])
                elapsed = time.monotonic() - t0

            self.assertTrue(reply.fallback_used)
            self.assertEqual(reply.model_used, "gemini-3.1-flash-lite")
            self.assertEqual(reply.text, "Resposta real via fallback.")
            self.assertGreaterEqual(elapsed, 0.95)
            self.assertLess(elapsed, 1.45)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
