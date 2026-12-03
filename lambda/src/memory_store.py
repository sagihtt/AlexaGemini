"""Memória persistente por falante (fatos permanentes + histórico recente com TTL) em S3."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, Sequence

from src.config import AppConfig
from src.models import SpeakerIdentity, Turn
from src.observability import redact_secrets

logger = logging.getLogger("alexa_gemini.memory")

MAX_FACTS_PER_SPEAKER = 15
MAX_FACT_CHARS = 200
MAX_RECENT_TURNS = 6
MAX_IN_MEMORY_PROFILES = 64


@dataclass
class SpeakerMemory:
    """Estado persistido de um falante específico (Voice ID ou conta)."""

    facts: list[str]
    recent_turns: list[Turn]
    recent_updated_at: float = 0.0

    def to_json_bytes(self) -> bytes:
        payload = {
            "facts": self.facts[:MAX_FACTS_PER_SPEAKER],
            "recent_turns": [t.to_session_dict() for t in self.recent_turns[-MAX_RECENT_TURNS:]],
            "recent_updated_at": round(self.recent_updated_at, 3),
        }
        return json.dumps(payload, ensure_ascii=False).encode()

    @classmethod
    def from_json_bytes(cls, raw: bytes) -> SpeakerMemory:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(data, dict):
            return cls(facts=[], recent_turns=[])

        raw_facts = data.get("facts", [])
        facts: list[str] = []
        if isinstance(raw_facts, list):
            for item in raw_facts:
                if isinstance(item, str) and item.strip():
                    facts.append(" ".join(item.split()).strip()[:MAX_FACT_CHARS])
                    if len(facts) >= MAX_FACTS_PER_SPEAKER:
                        break

        raw_turns = data.get("recent_turns", [])
        turns: list[Turn] = []
        if isinstance(raw_turns, list):
            for item in raw_turns:
                parsed = Turn.from_session_dict(item)
                if parsed is not None:
                    turns.append(parsed)
        turns = turns[-MAX_RECENT_TURNS:]
        if turns and turns[0].role != "user":
            turns = turns[1:]

        raw_ts = data.get("recent_updated_at", 0.0)
        updated_at = float(raw_ts) if isinstance(raw_ts, (int, float)) else 0.0
        return cls(facts=facts, recent_turns=turns, recent_updated_at=updated_at)


class MemoryBackend(Protocol):
    """Contrato de leitura e gravação de blobs JSON por chave."""

    def get_bytes(self, key: str) -> bytes | None: ...

    def put_bytes(self, key: str, data: bytes) -> None: ...


class Boto3S3MemoryBackend:
    """Backend S3 com timeouts curtos para nunca bloquear a resposta de voz."""

    def __init__(self, bucket: str, region: str = "us-east-1", client: Any = None) -> None:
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
                config=BotoConfig(
                    signature_version="s3v4",
                    connect_timeout=0.6,
                    read_timeout=0.9,
                    retries={"max_attempts": 1},
                ),
            )
        return self._client

    def get_bytes(self, key: str) -> bytes | None:
        try:
            resp = self._get_client().get_object(Bucket=self._bucket, Key=key)
            body = resp.get("Body")
            return bytes(body.read()) if body is not None else None
        except Exception as exc:
            err_text = str(exc)
            if "NoSuchKey" in err_text or "404" in err_text or "Not Found" in err_text:
                return None
            logger.warning(
                "Falha ao ler memória no S3 (%s).",
                redact_secrets(err_text[:180]),
            )
            return None

    def put_bytes(self, key: str, data: bytes) -> None:
        self._get_client().put_object(
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType="application/json; charset=utf-8",
        )


def resolve_speaker_scope(speaker: SpeakerIdentity | None) -> str | None:
    """Determina o identificador estável do falante priorizando Voice ID individual."""
    if speaker is None:
        return None
    if speaker.person_id:
        return f"person:{speaker.person_id}"
    if speaker.user_id:
        return f"user:{speaker.user_id}"
    if speaker.display_name:
        return f"name:{speaker.display_name.lower()}"
    return None


def _build_memory_s3_key(scope: str) -> str:
    digest = hashlib.sha256(scope.encode()).hexdigest()[:24]
    return f"Media/memory/v1/{digest}.json"


class UserMemoryStore:
    """Gerencia fatos permanentes e retomada de conversa por pessoa com cache em RAM."""

    def __init__(
        self,
        config: AppConfig,
        backend: MemoryBackend | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._config = config
        self._backend = backend
        self._clock = clock
        self._cache: dict[str, SpeakerMemory] = {}

    def _resolve_backend(self) -> MemoryBackend | None:
        if self._backend is not None:
            return self._backend
        if not self._config.s3_persistence_bucket:
            return None
        self._backend = Boto3S3MemoryBackend(
            bucket=self._config.s3_persistence_bucket,
            region=self._config.s3_persistence_region,
        )
        return self._backend

    def load(self, speaker: SpeakerIdentity | None) -> SpeakerMemory:
        """Carrega a memória do falante usando cache em RAM antes de consultar o S3."""
        if not self._config.enable_persistent_memory:
            return SpeakerMemory(facts=[], recent_turns=[])

        scope = resolve_speaker_scope(speaker)
        if not scope:
            return SpeakerMemory(facts=[], recent_turns=[])

        cached = self._cache.get(scope)
        if cached is not None:
            return cached

        backend = self._resolve_backend()
        record = SpeakerMemory(facts=[], recent_turns=[])
        if backend is not None:
            raw = backend.get_bytes(_build_memory_s3_key(scope))
            if raw:
                try:
                    record = SpeakerMemory.from_json_bytes(raw)
                except Exception as exc:
                    logger.warning("Memória S3 corrompida ignorada: %s", redact_secrets(str(exc)))

        self._remember(scope, record)
        return record

    def _remember(self, scope: str, record: SpeakerMemory) -> None:
        if len(self._cache) >= MAX_IN_MEMORY_PROFILES and scope not in self._cache:
            self._cache.clear()
        self._cache[scope] = record

    def _persist(self, scope: str, record: SpeakerMemory) -> None:
        self._remember(scope, record)
        backend = self._resolve_backend()
        if backend is None:
            return
        try:
            backend.put_bytes(_build_memory_s3_key(scope), record.to_json_bytes())
        except Exception as exc:
            logger.warning(
                "Falha ao salvar memória no S3 (%s).",
                redact_secrets(str(exc)[:180]),
            )

    def get_valid_recent_turns(self, speaker: SpeakerIdentity | None) -> list[Turn]:
        """Retorna os turnos recentes se ainda estiverem dentro da janela de TTL."""
        if not self._config.enable_persistent_memory:
            return []
        record = self.load(speaker)
        if not record.recent_turns or record.recent_updated_at <= 0:
            return []
        age_sec = max(0.0, self._clock() - record.recent_updated_at)
        if age_sec > self._config.recent_memory_ttl_sec:
            return []
        return list(record.recent_turns)

    def save_recent_turns(
        self,
        speaker: SpeakerIdentity | None,
        turns: Sequence[Turn],
    ) -> None:
        """Atualiza a conversa recente do falante preservando os fatos permanentes."""
        if not self._config.enable_persistent_memory:
            return
        scope = resolve_speaker_scope(speaker)
        if not scope:
            return
        record = self.load(speaker)
        trimmed = list(turns[-MAX_RECENT_TURNS:])
        if trimmed and trimmed[0].role != "user":
            trimmed = trimmed[1:]
        record.recent_turns = trimmed
        record.recent_updated_at = self._clock()
        self._persist(scope, record)

    def clear_recent_turns(self, speaker: SpeakerIdentity | None) -> None:
        """Zera a conversa recente mantendo os fatos permanentes salvos pelo usuário."""
        if not self._config.enable_persistent_memory:
            return
        scope = resolve_speaker_scope(speaker)
        if not scope:
            return
        record = self.load(speaker)
        if not record.recent_turns and record.recent_updated_at == 0.0:
            return
        record.recent_turns = []
        record.recent_updated_at = 0.0
        self._persist(scope, record)

    def add_fact(self, speaker: SpeakerIdentity | None, raw_fact: str) -> str | None:
        """Adiciona um fato permanente deduplicado para o falante atual."""
        if not self._config.enable_persistent_memory:
            return None
        scope = resolve_speaker_scope(speaker)
        cleaned = " ".join(raw_fact.split()).strip(" .;")[:MAX_FACT_CHARS]
        if not scope or not cleaned:
            return None

        record = self.load(speaker)
        lowered = cleaned.lower()
        record.facts = [f for f in record.facts if f.lower() != lowered]
        record.facts.append(cleaned)
        if len(record.facts) > MAX_FACTS_PER_SPEAKER:
            record.facts = record.facts[-MAX_FACTS_PER_SPEAKER:]
        self._persist(scope, record)
        return cleaned

    def get_facts(self, speaker: SpeakerIdentity | None) -> list[str]:
        """Lista os fatos permanentes registrados para quem está falando."""
        if not self._config.enable_persistent_memory:
            return []
        return list(self.load(speaker).facts)

    def clear_facts(self, speaker: SpeakerIdentity | None) -> int:
        """Remove todos os fatos permanentes do falante e retorna a quantidade apagada."""
        if not self._config.enable_persistent_memory:
            return 0
        scope = resolve_speaker_scope(speaker)
        if not scope:
            return 0
        record = self.load(speaker)
        removed = len(record.facts)
        record.facts = []
        self._persist(scope, record)
        return removed
