"""Mapeamento de intents da Alexa para prompts completos em português."""

from __future__ import annotations

import re

INTENT_PREFIXES: dict[str, str] = {
    "ConversaLivreIntent": "",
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

INTENT_CARRIER_ALIASES: dict[str, tuple[str, ...]] = {
    "ComoIntent": ("como",),
    "OQueIntent": ("o que",),
    "PorQueIntent": ("por que", "por quê", "porque"),
    "QuemIntent": ("quem",),
    "QualIntent": ("qual",),
    "QuaisIntent": ("quais",),
    "QuantoIntent": ("quanto",),
    "QuandoIntent": ("quando",),
    "OndeIntent": ("onde",),
    "TraduzirIntent": ("me traduza", "me traduz", "traduza", "traduz", "traduzir"),
    "ResumirIntent": ("me resuma", "me resume", "resuma", "resume", "resumir"),
    "ExplicarIntent": (
        "me explique",
        "me explica",
        "me explicar",
        "explique",
        "explica",
        "explicar",
    ),
    "PesquisarIntent": (
        "pesquise",
        "pesquisa",
        "pesquisar",
        "busque",
        "busca",
        "buscar",
        "procure",
        "procura",
        "procurar",
    ),
}

_WHITESPACE_RE = re.compile(r"\s+")


def is_query_intent(intent_name: str) -> bool:
    """Retorna True se o nome do intent corresponder a uma consulta ao Gemini."""
    return intent_name in INTENT_PREFIXES


def build_user_prompt(intent_name: str, raw_slot_value: str | None) -> str | None:
    """Reconstrói a pergunta completa evitando duplicação ou verbo isolado."""
    if not is_query_intent(intent_name) or raw_slot_value is None:
        return None

    cleaned = _WHITESPACE_RE.sub(" ", raw_slot_value).strip()
    if not cleaned:
        return None

    prefix = INTENT_PREFIXES[intent_name]
    if not prefix:
        return cleaned

    lowered = cleaned.lower()
    aliases = INTENT_CARRIER_ALIASES.get(intent_name, (prefix.strip().lower(),))
    for alias in aliases:
        if lowered == alias:
            return None
        if lowered.startswith(f"{alias} "):
            remainder = cleaned[len(alias) :].strip()
            if not remainder:
                return None
            return f"{prefix}{remainder}"

    return f"{prefix}{cleaned}"
