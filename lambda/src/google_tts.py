"""Síntese neural opcional via Google Cloud Text-to-Speech com cache em S3."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import time
import wave
from typing import Any, Callable, Optional, Protocol

from src.config import AppConfig
from src.gemini_client import HttpTransport, PooledHttpTransport
from src.observability import redact_secrets

logger = logging.getLogger("alexa_gemini.tts")

GOOGLE_TTS_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
DEFAULT_PRESIGN_EXPIRES_SEC = 900
LIVE_RING_SLOTS = 8
MAX_KNOWN_STATIC_KEYS = 256


class AudioStorage(Protocol):
    """Armazenamento de MP3 e geração de URL HTTPS assinada para a Alexa."""

    def exists(self, key: str) -> bool: ...

    def put_mp3(self, key: str, content: bytes) -> None: ...

    def presign_get(self, key: str, expires_in: int = DEFAULT_PRESIGN_EXPIRES_SEC) -> str: ...


class Boto3S3AudioStorage:
    """Persistência de áudios TTS no bucket S3 provisionado pela Alexa-Hosted."""

    def __init__(
        self,
        bucket: str,
        region: str = "us-east-1",
        client: Any = None,
    ) -> None:
        self._bucket = bucket
        self._region = region
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3
            from botocore.config import Config as BotoConfig

            self._client = boto3.client(
                "s3",
                region_name=self._region,
                config=BotoConfig(signature_version="s3v4"),
            )
        return self._client

    def exists(self, key: str) -> bool:
        try:
            self._get_client().head_object(Bucket=self._bucket, Key=key)
            return True
        except Exception:
            return False

    def put_mp3(self, key: str, content: bytes) -> None:
        self._get_client().put_object(
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType="audio/mpeg",
            CacheControl="public, max-age=2592000",
        )

    def presign_get(self, key: str, expires_in: int = DEFAULT_PRESIGN_EXPIRES_SEC) -> str:
        url: str = self._get_client().generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_in,
        )
        return url


def encode_wav_to_alexa_mp3(wav_bytes: bytes) -> bytes:
    """Converte WAV PCM LINEAR16 para MP3 48 kbps compatível com o player SSML da Alexa."""
    import lameenc

    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_rate = wav_file.getframerate()
        pcm_bytes = wav_file.readframes(wav_file.getnframes())

    encoder = lameenc.Encoder()
    encoder.set_bit_rate(48)
    encoder.set_in_sample_rate(sample_rate)
    encoder.set_channels(channels)
    encoder.set_quality(5)
    return bytes(encoder.encode(pcm_bytes) + encoder.flush())


def _build_static_cache_key(voice: str, speaking_rate: float, plain_text: str) -> str:
    payload = f"{voice}|{speaking_rate:.2f}|{plain_text}".encode()
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return f"Media/tts/v2/static/{digest}.mp3"


class GoogleTtsSynthesizer:
    """Sintetiza falas em MP3 no Google Cloud TTS com guarda estrita de latência."""

    def __init__(
        self,
        config: AppConfig,
        transport: Optional[HttpTransport] = None,
        storage: Optional[AudioStorage] = None,
        clock: Callable[[], float] = time.monotonic,
        mp3_encoder: Optional[Callable[[bytes], bytes]] = None,
    ) -> None:
        self._config = config
        self._transport = transport or PooledHttpTransport()
        self._storage = storage
        self._clock = clock
        self._mp3_encoder = mp3_encoder or encode_wav_to_alexa_mp3
        self._known_keys: set[str] = set()
        self._live_slot = 0

    def _resolve_storage(self) -> Optional[AudioStorage]:
        if self._storage is not None:
            return self._storage
        bucket = self._config.s3_persistence_bucket
        if not bucket:
            return None
        self._storage = Boto3S3AudioStorage(
            bucket=bucket,
            region=self._config.s3_persistence_region,
        )
        return self._storage

    def _compute_timeout(self, request_started_at: Optional[float]) -> Optional[float]:
        if request_started_at is None:
            return self._config.google_tts_timeout_sec
        elapsed = max(0.0, self._clock() - request_started_at)
        remaining = self._config.total_budget_sec - elapsed
        if remaining < self._config.google_tts_min_budget_sec:
            return None
        return min(self._config.google_tts_timeout_sec, max(0.8, remaining - 0.25))

    def _next_live_key(self) -> str:
        slot = self._live_slot % LIVE_RING_SLOTS
        self._live_slot += 1
        return f"Media/tts/v2/live/slot_{slot}.mp3"

    def _remember_static_key(self, key: str) -> None:
        if len(self._known_keys) >= MAX_KNOWN_STATIC_KEYS:
            self._known_keys.clear()
        self._known_keys.add(key)

    def synthesize_to_url(
        self,
        plain_text: str,
        *,
        request_started_at: Optional[float] = None,
        cacheable: bool = False,
    ) -> Optional[str]:
        """Gera MP3 no Google Cloud TTS, salva no S3 e retorna URL HTTPS assinada ou None."""
        if not self._config.google_tts_enabled:
            return None

        cleaned = " ".join(plain_text.split()).strip()
        if not cleaned:
            return None

        storage = self._resolve_storage()
        if storage is None:
            logger.warning("S3_PERSISTENCE_BUCKET ausente; usando voz nativa da Alexa.")
            return None

        voice = self._config.google_tts_voice
        key = (
            _build_static_cache_key(voice, self._config.google_tts_speaking_rate, cleaned)
            if cacheable
            else self._next_live_key()
        )

        try:
            if cacheable and key in self._known_keys:
                return storage.presign_get(key, expires_in=DEFAULT_PRESIGN_EXPIRES_SEC)

            if cacheable and storage.exists(key):
                self._remember_static_key(key)
                return storage.presign_get(key, expires_in=DEFAULT_PRESIGN_EXPIRES_SEC)

            timeout_sec = self._compute_timeout(request_started_at)
            if timeout_sec is None:
                logger.warning(
                    "Orçamento de tempo apertado após o Gemini; mantendo voz nativa da Alexa."
                )
                return None

            api_key = self._config.google_tts_api_key or self._config.api_key
            language_code = "-".join(voice.split("-")[:2])
            payload = {
                "input": {"text": cleaned},
                "voice": {
                    "languageCode": language_code,
                    "name": voice,
                },
                "audioConfig": {
                    "audioEncoding": "LINEAR16",
                    "sampleRateHertz": 24000,
                    "speakingRate": self._config.google_tts_speaking_rate,
                },
            }
            headers = {
                "Content-Type": "application/json",
                "X-Goog-Api-Key": api_key,
            }

            response = self._transport.post_json(
                GOOGLE_TTS_URL,
                headers,
                payload,
                timeout_sec,
            )
            if response.status_code != 200:
                logger.warning(
                    "Google Cloud TTS retornou HTTP %s (%s); usando voz nativa da Alexa.",
                    response.status_code,
                    redact_secrets(response.body[:200]),
                )
                return None

            parsed = json.loads(response.body)
            audio_b64 = parsed.get("audioContent")
            if not isinstance(audio_b64, str) or not audio_b64:
                logger.warning("Google Cloud TTS respondeu sem audioContent; usando voz nativa.")
                return None

            wav_bytes = base64.b64decode(audio_b64)
            mp3_bytes = self._mp3_encoder(wav_bytes)
            storage.put_mp3(key, mp3_bytes)
            if cacheable:
                self._remember_static_key(key)
            return storage.presign_get(key, expires_in=DEFAULT_PRESIGN_EXPIRES_SEC)
        except Exception as exc:
            logger.warning(
                "Falha no Google Cloud TTS (%s); usando voz nativa da Alexa.",
                redact_secrets(str(exc)),
            )
            return None
