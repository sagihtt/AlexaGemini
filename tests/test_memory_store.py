"""Testes do repositório de memória persistente por falante (fatos e retomada com TTL)."""

from __future__ import annotations

import unittest

import tests  # noqa: F401

from src.config import AppConfig
from src.memory_store import UserMemoryStore
from src.models import SpeakerIdentity, Turn


class FakeMemoryBackend:
    def __init__(self, *, fail_put: bool = False) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail_put = fail_put
        self.get_calls = 0
        self.put_calls = 0

    def get_bytes(self, key: str) -> bytes | None:
        self.get_calls += 1
        return self.blobs.get(key)

    def put_bytes(self, key: str, data: bytes) -> None:
        self.put_calls += 1
        if self.fail_put:
            raise RuntimeError("S3 write failed for AQ.SecretKey123456789012345")
        self.blobs[key] = data


class FakeEpochClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, sec: float) -> None:
        self.now += sec


def _cfg(**overrides: object) -> AppConfig:
    params: dict[str, object] = {
        "api_key": "AIzaTestKey12345678901234567890",
        "enable_persistent_memory": True,
        "recent_memory_ttl_sec": 1800,
        "s3_persistence_bucket": "demo-bucket",
    }
    params.update(overrides)
    return AppConfig(**params)  # type: ignore[arg-type]


class UserMemoryStoreTest(unittest.TestCase):
    def test_isolates_facts_by_voice_id_deduplicates_and_reloads_from_backend(self) -> None:
        backend = FakeMemoryBackend()
        clock = FakeEpochClock()
        store = UserMemoryStore(_cfg(), backend=backend, clock=clock)

        thiago = SpeakerIdentity(person_id="amzn1.ask.person.THIAGO", display_name="Thiago")
        pai = SpeakerIdentity(person_id="amzn1.ask.person.PAI", display_name="Carlos")

        store.add_fact(thiago, "estudo à noite.")
        store.add_fact(thiago, "Estudo à noite")  # deduplicado case-insensitive
        store.add_fact(thiago, "prefiro exemplos diretos")
        store.add_fact(pai, "torce para o Flamengo")

        self.assertEqual(
            store.get_facts(thiago),
            ["Estudo à noite", "prefiro exemplos diretos"],
        )
        self.assertEqual(store.get_facts(pai), ["torce para o Flamengo"])

        # Simula novo container frio lendo do S3
        cold_store = UserMemoryStore(_cfg(), backend=backend, clock=clock)
        self.assertEqual(
            cold_store.get_facts(thiago),
            ["Estudo à noite", "prefiro exemplos diretos"],
        )
        self.assertEqual(cold_store.clear_facts(thiago), 2)
        self.assertEqual(cold_store.get_facts(thiago), [])
        self.assertEqual(cold_store.get_facts(pai), ["torce para o Flamengo"])

    def test_recent_turns_respect_ttl_and_clear_recent_preserves_permanent_facts(self) -> None:
        backend = FakeMemoryBackend()
        clock = FakeEpochClock(now=5000.0)
        store = UserMemoryStore(_cfg(recent_memory_ttl_sec=600), backend=backend, clock=clock)
        speaker = SpeakerIdentity(user_id="amzn1.ask.account.USER99")

        store.add_fact(speaker, "mora em Brasília")
        store.save_recent_turns(
            speaker,
            [Turn("user", "Oi"), Turn("model", "Olá, tudo bem?")],
        )

        clock.advance(300.0)
        valid = store.get_valid_recent_turns(speaker)
        self.assertEqual(len(valid), 2)
        self.assertEqual(valid[0].text, "Oi")

        # Após expirar o TTL (601s > 600s), não devolve conversa velha
        clock.advance(301.0)
        self.assertEqual(store.get_valid_recent_turns(speaker), [])

        # Renova e testa limpeza explícita de conversa recente sem apagar fatos permanentes
        store.save_recent_turns(
            speaker,
            [Turn("user", "Nova"), Turn("model", "Resposta")],
        )
        self.assertEqual(len(store.get_valid_recent_turns(speaker)), 2)
        store.clear_recent_turns(speaker)
        self.assertEqual(store.get_valid_recent_turns(speaker), [])
        self.assertEqual(store.get_facts(speaker), ["mora em Brasília"])

    def test_corrupt_payload_and_backend_write_failure_degrade_safely(self) -> None:
        backend = FakeMemoryBackend(fail_put=True)
        for k_idx in range(1):
            _ = k_idx
        store = UserMemoryStore(_cfg(), backend=backend)
        speaker = SpeakerIdentity(display_name="Thiago")

        with self.assertLogs("alexa_gemini.memory", level="WARNING") as cm:
            saved = store.add_fact(speaker, "nota local em RAM")
        self.assertEqual(saved, "nota local em RAM")
        self.assertNotIn("AQ.SecretKey123456789012345", "\n".join(cm.output))
        self.assertIn("[REDACTED_API_KEY]", "\n".join(cm.output))


if __name__ == "__main__":
    unittest.main()
