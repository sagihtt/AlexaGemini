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
_PUNCT_STRIP_RE = re.compile(r"[,.;:!?\"']+")

_NATURAL_FAREWELLS = frozenset(
    {
        "era só isso",
        "era só isso mesmo",
        "valeu era só isso",
        "obrigado era só isso",
        "obrigada era só isso",
        "só isso valeu",
        "só isso obrigado",
        "só isso obrigada",
        "era isso valeu",
        "era isso obrigado",
        "não obrigado",
        "não obrigada",
        "nada não obrigado",
        "nada não obrigada",
        "não precisa mais",
        "tá ótimo obrigado",
        "tá ótimo valeu",
        "já resolveu valeu",
        "pode fechar",
        "pode encerrar",
        "encerrar conversa",
    }
)

_SAVE_FACT_PREFIXES = (
    "guarda na memória que ",
    "guarde na memória que ",
    "salva na memória que ",
    "salve na memória que ",
    "anota na memória que ",
    "lembra que ",
    "lembre que ",
    "guarda que ",
    "guarde que ",
    "anota aí que ",
    "anota que ",
    "memoriza que ",
    "memorize que ",
)

_LIST_FACTS_PHRASES = frozenset(
    {
        "o que você lembra sobre mim",
        "o que você sabe sobre mim",
        "quais são minhas memórias",
        "quais são minhas notas",
        "ler minha memória",
        "minha memória permanente",
    }
)

_CLEAR_FACTS_PHRASES = frozenset(
    {
        "apagar minha memória permanente",
        "apaga minha memória permanente",
        "limpar memória permanente",
        "limpa memória permanente",
        "esquecer meus fatos",
        "esquecer meus dados",
    }
)

_DEEP_SUBSTRINGS = (
    "em detalhes",
    "mais detalhes",
    "detalhado",
    "detalhada",
    "passo a passo",
    "aprofunde",
    "aprofundar",
    "aprofundado",
    "explique bem",
    "explica bem",
    "explica melhor",
    "explique melhor",
    "com exemplos",
    "por completo",
    "diferença entre",
    "vantagens e desvantagens",
    "prós e contras",
    "roteiro de",
    "plano de estudo",
)

_DEEP_PREFIXES = (
    "compare ",
    "compara ",
    "analise ",
    "analisa ",
    "demonstre ",
    "calcule ",
    "calcula ",
)


def _normalize_clean_phrase(text: str | None) -> str:
    if not text:
        return ""
    no_punct = _PUNCT_STRIP_RE.sub(" ", text.lower())
    return _WHITESPACE_RE.sub(" ", no_punct).strip()


def is_natural_farewell(text: str | None) -> bool:
    """Detecta despedidas naturais no meio do diálogo para encerrar sem gastar API."""
    normalized = _normalize_clean_phrase(text)
    return normalized in _NATURAL_FAREWELLS


def extract_memory_command(text: str | None) -> tuple[str, str] | None:
    """Extrai comandos de memória permanente ('save_fact', 'list_facts', 'clear_facts')."""
    if not text:
        return None
    compact = _WHITESPACE_RE.sub(" ", text).strip()
    normalized = _normalize_clean_phrase(compact)
    if normalized in _LIST_FACTS_PHRASES:
        return "list_facts", ""
    if normalized in _CLEAR_FACTS_PHRASES:
        return "clear_facts", ""

    lowered = compact.lower()
    for prefix in _SAVE_FACT_PREFIXES:
        if lowered.startswith(prefix):
            fact = compact[len(prefix) :].strip(" .;")
            if fact:
                return "save_fact", fact
            return None
    return None


def is_deep_query(text: str | None) -> bool:
    """Identifica pedidos que merecem raciocínio médio e resposta falada mais completa."""
    normalized = _normalize_clean_phrase(text)
    if not normalized:
        return False
    if any(sub in normalized for sub in _DEEP_SUBSTRINGS):
        return True
    return any(normalized.startswith(prefix) for prefix in _DEEP_PREFIXES)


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
