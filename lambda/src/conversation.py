"""Gerenciamento de histórico conversacional na sessão da Alexa."""

from __future__ import annotations

import json
from typing import Any

from src.models import Turn

HISTORY_KEY = "history"
LAST_SPEECH_KEY = "last_speech"
LAST_CARD_KEY = "last_card"


def _serialized_size_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _fit_single_turn_to_budget(turn: Turn, max_bytes: int) -> list[Turn]:
    """Reduz um único turno isolado caso exceda o limite de bytes disponível."""
    if max_bytes < 64:
        return []
    max_chars = max(16, (max_bytes - 48) // 2)
    candidate = [Turn(role=turn.role, text=turn.text[:max_chars])]
    while (
        _serialized_size_bytes([t.to_session_dict() for t in candidate]) > max_bytes
        and len(candidate[0].text) > 16
    ):
        half = max(16, len(candidate[0].text) // 2)
        candidate = [Turn(role=turn.role, text=candidate[0].text[:half])]
    return (
        candidate
        if _serialized_size_bytes([t.to_session_dict() for t in candidate]) <= max_bytes
        else []
    )


def _fit_single_pair_to_budget(user_text: str, model_text: str, max_bytes: int) -> list[Turn]:
    """Reduz um único par de turnos caso exceda o limite de bytes disponível."""
    if max_bytes < 96:
        return []
    max_chars_each = max(16, (max_bytes - 96) // 4)
    turns = [
        Turn(role="user", text=user_text[:max_chars_each]),
        Turn(role="model", text=model_text[:max_chars_each]),
    ]
    while _serialized_size_bytes([t.to_session_dict() for t in turns]) > max_bytes and len(
        turns[1].text
    ) > 16:
        turns = [
            Turn(role="user", text=turns[0].text[: max(16, len(turns[0].text) // 2)]),
            Turn(role="model", text=turns[1].text[: max(16, len(turns[1].text) // 2)]),
        ]
    return (
        turns
        if _serialized_size_bytes([t.to_session_dict() for t in turns]) <= max_bytes
        else []
    )


class ConversationManager:
    """Mantém janela deslizante de turnos respeitando o teto total de bytes da sessão."""

    def __init__(self, max_turns: int = 6, max_session_bytes: int = 12000) -> None:
        self._max_turns = max(0, max_turns)
        self._max_session_bytes = max(256, max_session_bytes)

    def get_history(self, session_attributes: dict[str, Any]) -> list[Turn]:
        """Lê e valida o histórico salvo nos atributos de sessão."""
        raw_history = session_attributes.get(HISTORY_KEY)
        if not isinstance(raw_history, list):
            return []

        turns: list[Turn] = []
        for item in raw_history:
            parsed = Turn.from_session_dict(item)
            if parsed is not None:
                turns.append(parsed)
        return turns

    def _enforce_total_session_budget(self, session_attributes: dict[str, Any]) -> list[Turn]:
        """Poda histórico, cartão e última fala se a sessão exceder o orçamento."""
        turns = self.get_history(session_attributes)
        if turns and turns[0].role != "user":
            turns = turns[1:]
            session_attributes[HISTORY_KEY] = [t.to_session_dict() for t in turns]

        while (
            len(turns) > 2
            and _serialized_size_bytes(session_attributes) > self._max_session_bytes
        ):
            turns = turns[2:]
            session_attributes[HISTORY_KEY] = [t.to_session_dict() for t in turns]

        if turns and _serialized_size_bytes(session_attributes) > self._max_session_bytes:
            without_history = {k: v for k, v in session_attributes.items() if k != HISTORY_KEY}
            available_for_history = (
                self._max_session_bytes - _serialized_size_bytes(without_history) - 32
            )
            if len(turns) >= 2:
                turns = _fit_single_pair_to_budget(
                    turns[-2].text,
                    turns[-1].text,
                    available_for_history,
                )
            else:
                turns = _fit_single_turn_to_budget(turns[0], available_for_history)
            session_attributes[HISTORY_KEY] = [t.to_session_dict() for t in turns]

        card = session_attributes.get(LAST_CARD_KEY)
        if (
            isinstance(card, str)
            and _serialized_size_bytes(session_attributes) > self._max_session_bytes
        ):
            while (
                len(card) > 32
                and _serialized_size_bytes(session_attributes) > self._max_session_bytes
            ):
                card = card[: max(32, len(card) // 2)]
                session_attributes[LAST_CARD_KEY] = card

        if _serialized_size_bytes(session_attributes) > self._max_session_bytes:
            session_attributes.pop(LAST_CARD_KEY, None)

        if _serialized_size_bytes(session_attributes) > self._max_session_bytes:
            session_attributes.pop(LAST_SPEECH_KEY, None)

        return turns

    def append_exchange(
        self,
        session_attributes: dict[str, Any],
        user_text: str,
        model_text: str,
        *,
        enforce_budget: bool = True,
    ) -> list[Turn]:
        """Registra um par pergunta/resposta e aplica corte por turnos e bytes totais."""
        if self._max_turns == 0:
            session_attributes[HISTORY_KEY] = []
            return []

        cleaned_user = user_text.strip()
        cleaned_model = model_text.strip()
        if not cleaned_user or not cleaned_model:
            return self.get_history(session_attributes)

        turns = self.get_history(session_attributes)
        turns.append(Turn(role="user", text=cleaned_user))
        turns.append(Turn(role="model", text=cleaned_model))

        if len(turns) > self._max_turns:
            turns = turns[-self._max_turns :]

        if turns and turns[0].role != "user":
            turns = turns[1:]

        session_attributes[HISTORY_KEY] = [turn.to_session_dict() for turn in turns]
        if enforce_budget:
            return self._enforce_total_session_budget(session_attributes)
        return turns

    def save_last_reply(
        self,
        session_attributes: dict[str, Any],
        speech: str,
        card_content: str,
    ) -> None:
        """Guarda a última resposta e garante que a sessão completa respeite o limite."""
        session_attributes[LAST_SPEECH_KEY] = speech
        session_attributes[LAST_CARD_KEY] = card_content
        self._enforce_total_session_budget(session_attributes)

    def record_exchange_and_reply(
        self,
        session_attributes: dict[str, Any],
        user_text: str,
        model_text: str,
        speech: str,
        card_content: str,
    ) -> list[Turn]:
        """Atualiza histórico e última resposta podando o orçamento da sessão uma única vez."""
        self.append_exchange(
            session_attributes,
            user_text,
            model_text,
            enforce_budget=False,
        )
        session_attributes[LAST_SPEECH_KEY] = speech
        session_attributes[LAST_CARD_KEY] = card_content
        return self._enforce_total_session_budget(session_attributes)

    def get_last_reply(self, session_attributes: dict[str, Any]) -> tuple[str, str] | None:
        """Retorna (speech, card_content) da última interação se disponível."""
        speech = session_attributes.get(LAST_SPEECH_KEY)
        card_content = session_attributes.get(LAST_CARD_KEY)
        if isinstance(speech, str) and speech.strip():
            has_card = isinstance(card_content, str) and card_content.strip()
            card = card_content if has_card else speech
            return speech, card
        return None

    def clear(self, session_attributes: dict[str, Any]) -> None:
        """Limpa histórico de conversa e última resposta da sessão."""
        session_attributes.pop(HISTORY_KEY, None)
        session_attributes.pop(LAST_SPEECH_KEY, None)
        session_attributes.pop(LAST_CARD_KEY, None)
