"""Testes do módulo opcional de síntese Google Cloud TTS com cache S3 e fallback."""

from __future__ import annotations

import base64
import json
import unittest
from typing import Any

import tests  # noqa: F401

from src.config import AppConfig
from src.exceptions import GeminiTimeoutError
from src.gemini_client import HttpResponse
from src.google_tts import GoogleTtsSynthesizer
from src.speech_formatter import build_audio_tag


class FakeTransport:
    def __init__(self, outcome: HttpResponse | Exception) -> None:
        self.outcome = outcome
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
                "headers": dict(headers),
                "payload": payload,
                "timeout_sec": timeout_sec,
            }
        )
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class FakeStorage:
    def __init__(
        self,
        *,
        pre_existing: dict[str, bytes] | None = None,
        fail_put: bool = False,
    ) -> None:
        self.objects: dict[str, bytes] = dict(pre_existing or {})
        self.fail_put = fail_put
        self.exists_calls: list[str] = []
        self.put_calls: list[str] = []
        self.presign_calls: list[tuple[str, int]] = []

    def exists(self, key: str) -> bool:
        self.exists_calls.append(key)
        return key in self.objects

    def put_mp3(self, key: str, content: bytes) -> None:
        self.put_calls.append(key)
        if self.fail_put:
            raise RuntimeError("S3 write denied for AQ.SecretToken123456789012")
        self.objects[key] = content

    def presign_get(self, key: str, expires_in: int = 60) -> str:
        self.presign_calls.append((key, expires_in))
        return f"https://bucket.s3.amazonaws.com/{key}?X-Amz-Algorithm=AWS4&X-Amz-Signature=abc"


def _tts_config(**overrides: Any) -> AppConfig:
    base: dict[str, Any] = {
        "api_key": "AQ.GeminiKey12345678901234567890",
        "google_tts_enabled": True,
        "google_tts_voice": "pt-BR-Neural2-B",
        "s3_persistence_bucket": "alexa-hosted-demo-bucket",
        "total_budget_sec": 7.2,
        "google_tts_timeout_sec": 2.4,
        "google_tts_min_budget_sec": 1.6,
    }
    base.update(overrides)
    return AppConfig(**base)


class GoogleTtsTest(unittest.TestCase):
    def test_synthesizes_wav_encodes_to_48kbps_mp3_caches_and_escapes_url(self) -> None:
        wav_raw = b"RIFF-fake-wav-bytes"
        mp3_encoded = b"ID3-encoded-48kbps-mp3"
        b64 = base64.b64encode(wav_raw).decode("ascii")
        transport = FakeTransport(
            HttpResponse(status_code=200, body=json.dumps({"audioContent": b64}))
        )
        storage = FakeStorage()
        encoder_inputs: list[bytes] = []

        def fake_encoder(data: bytes) -> bytes:
            encoder_inputs.append(data)
            return mp3_encoded

        synth = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=transport,
            storage=storage,
            mp3_encoder=fake_encoder,
        )

        url = synth.synthesize_to_url("Olá Thiago!   Tudo certo?", cacheable=True)
        self.assertIsNotNone(url)
        assert url is not None
        self.assertEqual(len(transport.calls), 1)
        call = transport.calls[0]
        self.assertEqual(call["headers"]["X-Goog-Api-Key"], "AQ.GeminiKey12345678901234567890")
        self.assertEqual(call["payload"]["voice"]["languageCode"], "pt-BR")
        self.assertEqual(call["payload"]["voice"]["name"], "pt-BR-Neural2-B")
        self.assertEqual(call["payload"]["audioConfig"]["audioEncoding"], "LINEAR16")
        self.assertEqual(call["payload"]["audioConfig"]["sampleRateHertz"], 24000)
        self.assertEqual(encoder_inputs, [wav_raw])

        saved_key = storage.put_calls[0]
        self.assertTrue(saved_key.startswith("Media/tts/v2/static/"))
        self.assertEqual(storage.objects[saved_key], mp3_encoded)
        self.assertEqual(storage.presign_calls[0][1], 900)

        audio_tag = build_audio_tag(url)
        self.assertIn("&amp;X-Amz-Signature=abc", audio_tag)

        # Segunda chamada com mesmo texto deve usar cache em memória (0 chamadas HTTP/S3 put)
        url_cached = synth.synthesize_to_url("Olá Thiago! Tudo certo?", cacheable=True)
        self.assertEqual(url_cached, url)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(len(storage.put_calls), 1)

        # Respostas dinâmicas (cacheable=False) usam buffer circular de 8 slots sem poluir S3
        dyn_synth = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=FakeTransport(
                HttpResponse(status_code=200, body=json.dumps({"audioContent": b64}))
            ),
            storage=FakeStorage(),
            mp3_encoder=fake_encoder,
        )
        for idx in range(10):
            dyn_synth.synthesize_to_url(f"Frase dinâmica {idx}", cacheable=False)
        self.assertEqual(len(dyn_synth._known_keys), 0)
        self.assertEqual(dyn_synth._storage.put_calls[0], "Media/tts/v2/live/slot_0.mp3")  # type: ignore[union-attr]
        self.assertEqual(dyn_synth._storage.put_calls[8], "Media/tts/v2/live/slot_0.mp3")  # type: ignore[union-attr]

    def test_reuses_s3_object_on_cold_start_when_cacheable(self) -> None:
        b64 = base64.b64encode(b"audio").decode("ascii")
        transport = FakeTransport(
            HttpResponse(status_code=200, body=json.dumps({"audioContent": b64}))
        )
        storage = FakeStorage()
        first_synth = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=transport,
            storage=storage,
            mp3_encoder=lambda data: data,
        )
        first_url = first_synth.synthesize_to_url("Memória zerada.", cacheable=True)
        self.assertIsNotNone(first_url)
        self.assertEqual(len(transport.calls), 1)

        # Simula outro processo (cache em memória vazio, mas objeto já existe no S3)
        cold_synth = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=transport,
            storage=storage,
            mp3_encoder=lambda data: data,
        )
        cold_url = cold_synth.synthesize_to_url("Memória zerada.", cacheable=True)
        self.assertEqual(cold_url, first_url)
        self.assertEqual(len(transport.calls), 1)

    def test_skips_tts_when_remaining_budget_is_below_minimum(self) -> None:
        b64 = base64.b64encode(b"audio").decode("ascii")
        transport = FakeTransport(
            HttpResponse(status_code=200, body=json.dumps({"audioContent": b64}))
        )
        storage = FakeStorage()
        # t=10.0 inicio, t=15.9 atual -> resta 1.3s < 1.6s minimo
        synth = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=transport,
            storage=storage,
            clock=lambda: 15.9,
        )
        result = synth.synthesize_to_url("Texto dinâmico", request_started_at=10.0, cacheable=False)
        self.assertIsNone(result)
        self.assertEqual(len(transport.calls), 0)

    def test_returns_none_on_http_error_timeout_missing_bucket_and_s3_error(self) -> None:
        # 1. HTTP 403
        synth_403 = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=FakeTransport(HttpResponse(status_code=403, body="API not enabled")),
            storage=FakeStorage(),
        )
        with self.assertLogs("alexa_gemini.tts", level="WARNING") as cm:
            self.assertIsNone(synth_403.synthesize_to_url("Teste"))
        self.assertIn("HTTP 403", "\n".join(cm.output))

        # 2. Timeout
        synth_timeout = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=FakeTransport(GeminiTimeoutError("timeout")),
            storage=FakeStorage(),
        )
        self.assertIsNone(synth_timeout.synthesize_to_url("Teste"))

        # 3. Bucket S3 ausente
        synth_no_bucket = GoogleTtsSynthesizer(
            config=_tts_config(s3_persistence_bucket=""),
            transport=FakeTransport(HttpResponse(status_code=200, body="{}")),
        )
        self.assertIsNone(synth_no_bucket.synthesize_to_url("Teste"))

        # 4. Erro no S3 com redação de segredo no log
        b64 = base64.b64encode(b"audio").decode("ascii")
        synth_s3_fail = GoogleTtsSynthesizer(
            config=_tts_config(),
            transport=FakeTransport(
                HttpResponse(status_code=200, body=json.dumps({"audioContent": b64}))
            ),
            storage=FakeStorage(fail_put=True),
            mp3_encoder=lambda data: data,
        )
        with self.assertLogs("alexa_gemini.tts", level="WARNING") as cm_s3:
            self.assertIsNone(synth_s3_fail.synthesize_to_url("Teste"))
        joined = "\n".join(cm_s3.output)
        self.assertNotIn("AQ.SecretToken123456789012", joined)
        self.assertIn("[REDACTED_API_KEY]", joined)


if __name__ == "__main__":
    unittest.main()
