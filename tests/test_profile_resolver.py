"""Testes de resolução do primeiro nome via Voice ID, perfil Alexa e fallback."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

import tests  # noqa: F401
from src.config import AppConfig
from src.profile_resolver import USER_NAME_SESSION_KEY, resolve_user_name


class FakeUpsClient:
    def __init__(
        self,
        *,
        person_name: str | Exception | None = None,
        profile_name: str | Exception | None = None,
    ) -> None:
        self.person_name = person_name
        self.profile_name = profile_name
        self.person_calls = 0
        self.profile_calls = 0

    def get_person_profile_given_name(self) -> str | None:
        self.person_calls += 1
        if isinstance(self.person_name, Exception):
            raise self.person_name
        return self.person_name

    def get_profile_given_name(self) -> str | None:
        self.profile_calls += 1
        if isinstance(self.profile_name, Exception):
            raise self.profile_name
        return self.profile_name


def _make_handler_input(ups_client: FakeUpsClient | None, *, has_person: bool) -> Any:
    person = object() if has_person else None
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
    def test_prefers_person_voice_id_name_and_caches_in_session(self) -> None:
        ups = FakeUpsClient(person_name="Mariana", profile_name="Thiago")
        handler_input = _make_handler_input(ups, has_person=True)
        session: dict[str, Any] = {}
        cfg = _make_config(user_name="Fallback")

        first = resolve_user_name(handler_input, cfg, session)
        second = resolve_user_name(handler_input, cfg, session)

        self.assertEqual(first, "Mariana")
        self.assertEqual(second, "Mariana")
        self.assertEqual(session[USER_NAME_SESSION_KEY], "Mariana")
        self.assertEqual(ups.person_calls, 1)
        self.assertEqual(ups.profile_calls, 0)

    def test_falls_back_to_account_given_name_when_no_voice_id_person(self) -> None:
        ups = FakeUpsClient(person_name="Mariana", profile_name="Thiago")
        handler_input = _make_handler_input(ups, has_person=False)
        session: dict[str, Any] = {}

        resolved = resolve_user_name(handler_input, _make_config(), session)

        self.assertEqual(resolved, "Thiago")
        self.assertEqual(ups.person_calls, 0)
        self.assertEqual(ups.profile_calls, 1)

    def test_falls_back_to_config_user_name_when_ups_raises_permission_error(self) -> None:
        ups = FakeUpsClient(
            person_name=RuntimeError("403 Forbidden"),
            profile_name=RuntimeError("403 Forbidden"),
        )
        handler_input = _make_handler_input(ups, has_person=True)
        session: dict[str, Any] = {}

        resolved = resolve_user_name(handler_input, _make_config(user_name="Thiago"), session)

        self.assertEqual(resolved, "Thiago")
        self.assertEqual(session[USER_NAME_SESSION_KEY], "Thiago")

    def test_skips_ups_when_use_alexa_profile_name_is_disabled(self) -> None:
        ups = FakeUpsClient(person_name="Mariana", profile_name="Outro")
        handler_input = _make_handler_input(ups, has_person=True)
        session: dict[str, Any] = {}
        cfg = _make_config(use_alexa_profile_name=False, user_name="Thiago")

        resolved = resolve_user_name(handler_input, cfg, session)

        self.assertEqual(resolved, "Thiago")
        self.assertEqual(ups.person_calls, 0)
        self.assertEqual(ups.profile_calls, 0)


if __name__ == "__main__":
    unittest.main()
