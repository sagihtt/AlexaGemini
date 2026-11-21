"""Gerenciamento de histórico conversacional na sessão da Alexa."""

from __future__ import annotations

import json
from typing import Any

from src.models import Turn

HISTORY_KEY = "history"
LAST_SPEECH_KEY = "last_speech"
LAST_CARD_KEY = "last_card"


def _serialized_size_bytes(turns: list[Turn]) -> int:
    payload = [turn.to_session_dict() for turn in turns]
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def _fit_single_pair_to_budget(user_text: str, model_text: str, max_bytes: int) -> list[Turn]:
    """Reduz um único par de turnos caso exceda o limite de bytes da sessão."""
    max_chars_each = max(32, (max_bytes - 128) // 4)
    turns = [
        Turn(role="user", text=user_text[:max_chars_each]),
        Turn(role="model", text=model_text[:max_chars_each]),
    ]
    while _serialized_size_bytes(turns) > max_bytes and len(turns[1].text) > 16:
        turns = [
            Turn(role="user", text=turns[0].text[: max(16, len(turns[0].text) // 2)]),
            Turn(role="model", text=turns[1].text[: max(16, len(turns[1].text) // 2)]),
        ]
    return turns if _serialized_size_bytes(turns) <= max_bytes else []


class ConversationManager:
    """Mantém janela deslizante de turnos respeitando o teto de bytes da Alexa."""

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

    def append_exchange(
        self,
        session_attributes: dict[str, Any],
        user_text: str,
        model_text: str,
    ) -> list[Turn]:
        """Registra um par pergunta/resposta e aplica corte por turnos e bytes."""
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

        while len(turns) > 2 and _serialized_size_bytes(turns) > self._max_session_bytes:
            turns = turns[2:]

        if turns and _serialized_size_bytes(turns) > self._max_session_bytes:
            turns = _fit_single_pair_to_budget(
                turns[-2].text if len(turns) >= 2 else cleaned_user,
                turns[-1].text,
                self._max_session_bytes,
            )

        session_attributes[HISTORY_KEY] = [turn.to_session_dict() for turn in turns]
        return turns

    def save_last_reply(
        self,
        session_attributes: dict[str, Any],
        speech: str,
        card_content: str,
    ) -> None:
        """Guarda a última resposta para atender comandos de repetição."""
        session_attributes[LAST_SPEECH_KEY] = speech
        session_attributes[LAST_CARD_KEY] = card_content

    def get_last_reply(self, session_attributes: dict[str, Any]) -> tuple[str, str] | None:
        """Retorna (speech, card_content) da última interação se disponível."""
        speech = session_attributes.get(LAST_SPEECH_KEY)
        card_content = session_attributes.get(LAST_CARD_KEY)
        if isinstance(speech, str) and speech.strip():
            card = card_content if isinstance(card_content, str) and card_content.strip() else speech
            return speech, card
        return None

    def clear(self, session_attributes: dict[str, Any]) -> None:
        """Limpa histórico de conversa e última resposta da sessão."""
        session_attributes.pop(HISTORY_KEY, None)
        session_attributes.pop(LAST_SPEECH_KEY, None)
        session_attributes.pop(LAST_CARD_KEY, None)
