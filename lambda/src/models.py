"""Modelos imutáveis de dados usados entre os módulos do assistente."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class Turn:
    """Representa uma mensagem do usuário ou do modelo no histórico da sessão."""

    role: Literal["user", "model"]
    text: str

    def to_gemini_dict(self) -> dict[str, Any]:
        """Converte o turno para o formato esperado pela API generateContent."""
        return {"role": self.role, "parts": [{"text": self.text}]}

    def to_session_dict(self) -> dict[str, str]:
        """Serializa o turno de forma compacta para session_attributes da Alexa."""
        return {"role": self.role, "text": self.text}

    @classmethod
    def from_session_dict(cls, raw: Any) -> Turn | None:
        """Reconstrói um turno salvo em sessão, ignorando entradas malformadas."""
        if not isinstance(raw, dict):
            return None
        role = raw.get("role")
        text = raw.get("text")
        if role not in ("user", "model") or not isinstance(text, str):
            return None
        cleaned = text.strip()
        if not cleaned:
            return None
        return cls(role=role, text=cleaned)


@dataclass(frozen=True)
class GroundingSource:
    """Fonte web retornada pelo Google Search Grounding."""

    title: str
    uri: str


@dataclass(frozen=True)
class GeminiResponse:
    """Resposta normalizada produzida pelo cliente do Gemini."""

    text: str
    model_used: str
    latency_ms: int
    fallback_used: bool = False
    sources: tuple[GroundingSource, ...] = ()
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    thoughts_tokens: int | None = None
    finish_reason: str | None = None


@dataclass(frozen=True)
class SpeakerIdentity:
    """Identidade do falante atual (Voice ID Alexa ou primeiro nome conhecido)."""

    display_name: str | None = None
    person_id: str | None = None
    profile_note: str | None = None
    user_id: str | None = None

    @property
    def is_recognized_voice(self) -> bool:
        """Indica se a Alexa identificou o falante via Voice ID."""
        return bool(self.person_id)

    @property
    def has_speech_addressing(self) -> bool:
        """Indica se existe nome ou personId para personalizar a fala."""
        return bool(self.display_name or self.person_id)


@dataclass(frozen=True)
class PersonalizedMessage:
    """Par de mensagens puras com e sem marcador `{name}` para renderização."""

    named_template: str
    generic_text: str


@dataclass(frozen=True)
class SkillReply:
    """Resposta pronta para renderização pela camada ASK SDK."""

    speech: str
    reprompt: str | None
    card_title: str
    card_content: str
    should_end_session: bool = False
