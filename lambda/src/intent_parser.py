"""Mapeamento de intents da Alexa para prompts completos em português."""

from __future__ import annotations

import re

INTENT_PREFIXES: dict[str, str] = {
    "PerguntarIntent": "",
    "ComoIntent": "Como ",
    "OQueIntent": "O que ",
    "PorQueIntent": "Por que ",
    "QuemIntent": "Quem ",
    "QualIntent": "Qual ",
    "QuaisIntent": "Quais ",
    "QuantoIntent": "Quanto ",
    "QuandoIntent": "Quando ",
    "OndeIntent": "Onde ",
    "TraduzirIntent": "Traduza ",
    "ResumirIntent": "Resuma ",
    "ExplicarIntent": "Explique ",
    "PesquisarIntent": "Pesquise ",
}

_WHITESPACE_RE = re.compile(r"\s+")


def is_query_intent(intent_name: str) -> bool:
    """Retorna True se o nome do intent corresponder a uma consulta ao Gemini."""
    return intent_name in INTENT_PREFIXES


def build_user_prompt(intent_name: str, raw_slot_value: str | None) -> str | None:
    """Reconstrói a pergunta completa evitando duplicação ou palavra isolada."""
    if not is_query_intent(intent_name) or raw_slot_value is None:
        return None

    cleaned = _WHITESPACE_RE.sub(" ", raw_slot_value).strip()
    if not cleaned:
        return None

    prefix = INTENT_PREFIXES[intent_name]
    if not prefix:
        return cleaned

    normalized_prefix = prefix.strip().lower()
    lowered = cleaned.lower()
    if lowered == normalized_prefix:
        return None
    if lowered.startswith(f"{normalized_prefix} "):
        return cleaned[0].upper() + cleaned[1:]

    return f"{prefix}{cleaned}"
