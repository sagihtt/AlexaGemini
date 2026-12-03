"""Testes de resolução da identidade via Alexa Voice ID, perfil e fallback."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

import tests  # noqa: F401

from src.config import AppConfig, parse_person_profiles
from src.profile_resolver import ACCOUNT_NAME_SESSION_KEY, resolve_speaker


class FakeUpsClient:
    def __init__(self, *, profile_name: str | Exception | None = None) -> None:
        self.profile_name = profile_name
        self.profile_calls = 0

    def get_profile_given_name(self) -> str | None:
        self.profile_calls += 1
        if isinstance(self.profile_name, Exception):
            raise self.profile_name
        return self.profile_name


def _make_handler_input(ups_client: FakeUpsClient | None, *, person_id: str | None) -> Any:
    person = SimpleNamespace(person_id=person_id) if person_id is not None else None
    envelope = SimpleNamespace(context=SimpleNamespace(system=SimpleNamespace(person=person)))
    factory = (
        SimpleNamespace(get_ups_service=lambda: ups_client) if ups_client is not None else None
    )
    return SimpleNamespace(request_envelope=envelope, service_client_factory=factory)


def _make_config(**overrides: Any) -> AppConfig:
    params: dict[str, Any] = {
        "api_key": "AIzaTestKey12345678901234567890",
        "user_name": "",
        "use_alexa_profile_name": True,
    }
    params.update(overrides)
    return AppConfig(**params)


class ProfileResolverTest(unittest.TestCase):
    def test_uses_live_person_id_without_calling_ups_and_handles_speaker_switch(self) -> None:
        ups = FakeUpsClient(profile_name="ContaFixa")
        session: dict[str, Any] = {}
        cfg = _make_config(user_name="Fallback")

        first = resolve_speaker(
            _make_handler_input(ups, person_id="amzn1.ask.person.ALICE"),
            cfg,
            session,
        )
        second = resolve_speaker(
            _make_handler_input(ups, person_id="amzn1.ask.person.BOB"),
            cfg,
            session,
        )

        self.assertEqual(first.person_id, "amzn1.ask.person.ALICE")
        self.assertIsNone(first.display_name)
        self.assertEqual(second.person_id, "amzn1.ask.person.BOB")
        self.assertEqual(ups.profile_calls, 0)
        self.assertNotIn(ACCOUNT_NAME_SESSION_KEY, session)

    def test_enriches_voice_id_with_mapped_person_profile_for_gemini(self) -> None:
        profiles = parse_person_profiles(
            "amzn1.ask.person.THIAGO=Thiago: gosta de tecnologia;"
            "amzn1.ask.person.MARIA=Maria: respostas curtas do dia a dia"
        )
        cfg = _make_config(person_profiles=profiles)
        session: dict[str, Any] = {}

        t_speaker = resolve_speaker(
            _make_handler_input(None, person_id="amzn1.ask.person.THIAGO"),
            cfg,
            session,
        )
        m_speaker = resolve_speaker(
            _make_handler_input(None, person_id="amzn1.ask.person.MARIA"),
            cfg,
            session,
        )

        self.assertEqual(t_speaker.person_id, "amzn1.ask.person.THIAGO")
        self.assertEqual(t_speaker.display_name, "Thiago")
        self.assertEqual(t_speaker.profile_note, "gosta de tecnologia")
        self.assertEqual(m_speaker.display_name, "Maria")
        self.assertEqual(m_speaker.profile_note, "respostas curtas do dia a dia")

    def test_falls_back_to_account_given_name_and_caches_once_when_no_voice_id(self) -> None:
        ups = FakeUpsClient(profile_name="Thiago")
        handler_input = _make_handler_input(ups, person_id=None)
        session: dict[str, Any] = {}

        first = resolve_speaker(handler_input, _make_config(), session)
        second = resolve_speaker(handler_input, _make_config(), session)

        self.assertEqual(first.display_name, "Thiago")
        self.assertIsNone(first.person_id)
        self.assertEqual(second.display_name, "Thiago")
        self.assertEqual(ups.profile_calls, 1)
        self.assertEqual(session[ACCOUNT_NAME_SESSION_KEY], "Thiago")

    def test_falls_back_to_config_user_name_when_ups_raises_permission_error(self) -> None:
        ups = FakeUpsClient(profile_name=RuntimeError("403 Forbidden"))
        handler_input = _make_handler_input(ups, person_id=None)
        session: dict[str, Any] = {}

        speaker = resolve_speaker(handler_input, _make_config(user_name="Thiago"), session)

        self.assertEqual(speaker.display_name, "Thiago")
        self.assertEqual(session[ACCOUNT_NAME_SESSION_KEY], "Thiago")

    def test_ignores_malformed_person_id_and_skips_ups_when_disabled(self) -> None:
        ups = FakeUpsClient(profile_name="Outro")
        handler_input = _make_handler_input(ups, person_id='bad"/><tag>')
        session: dict[str, Any] = {}
        cfg = _make_config(use_alexa_profile_name=False, user_name="Thiago")

        speaker = resolve_speaker(handler_input, cfg, session)

        self.assertIsNone(speaker.person_id)
        self.assertEqual(speaker.display_name, "Thiago")
        self.assertEqual(ups.profile_calls, 0)


if __name__ == "__main__":
    unittest.main()
