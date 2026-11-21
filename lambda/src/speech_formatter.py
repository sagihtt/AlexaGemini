"""Sanitização, truncamento inteligente e escape XML/SSML para respostas da Alexa."""

from __future__ import annotations

import re
from collections.abc import Sequence
from xml.sax.saxutils import escape

from src.models import GroundingSource

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\n?")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_URL_RE = re.compile(r"https?://\S+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+", re.MULTILINE)
_INLINE_MD_RE = re.compile(r"[*_`~]")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_ALL_WHITESPACE_RE = re.compile(r"\s+")


def _clean_markdown_text(text: str, *, preserve_newlines: bool) -> str:
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _FENCE_RE.sub("", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _BLOCKQUOTE_RE.sub("", cleaned)
    cleaned = _LIST_PREFIX_RE.sub("", cleaned)
    cleaned = _INLINE_MD_RE.sub("", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)

    if preserve_newlines:
        lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in cleaned.splitlines()]
        joined = "\n".join(line for line in lines if line)
        return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()

    return _ALL_WHITESPACE_RE.sub(" ", cleaned).strip()


def strip_markdown(text: str) -> str:
    """Remove marcações visuais, URLs e emojis para leitura limpa em voz."""
    return _clean_markdown_text(text, preserve_newlines=False)


def truncate_smart(text: str, max_chars: int) -> str:
    """Corta o texto preferindo fim de frase ou fronteira de palavra."""
    normalized = _ALL_WHITESPACE_RE.sub(" ", text).strip()
    if max_chars <= 0 or len(normalized) <= max_chars:
        return normalized

    window = normalized[:max_chars]
    last_sentence = max(window.rfind("."), window.rfind("!"), window.rfind("?"))
    if last_sentence >= int(max_chars * 0.4):
        return window[: last_sentence + 1].strip()

    budget = max(1, max_chars - 1)
    cut_window = normalized[:budget]
    if " " in cut_window:
        word_cut = cut_window.rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(word_cut) >= int(max_chars * 0.2):
            return f"{word_cut}."

    return f"{cut_window.rstrip(' ,;:-')}."


def format_for_alexa_speech(text: str, max_chars: int = 650) -> str:
    """Prepara a resposta para o motor TTS/SSML da Alexa."""
    plain = strip_markdown(text)
    if not plain:
        return "Não encontrei uma resposta para isso."
    shortened = truncate_smart(plain, max_chars=max_chars)
    return escape(shortened)


def format_for_card(text: str, sources: Sequence[GroundingSource] = ()) -> str:
    """Formata o texto completo e as fontes citadas para exibição no app Alexa."""
    body = _clean_markdown_text(text, preserve_newlines=True)
    if not body:
        body = "Resposta indisponível."

    unique_sources: list[GroundingSource] = []
    seen_uris: set[str] = set()
    for source in sources:
        if source.uri and source.uri not in seen_uris:
            seen_uris.add(source.uri)
            unique_sources.append(source)
        if len(unique_sources) >= 3:
            break

    if not unique_sources:
        return body

    source_lines = ["Fontes:"]
    for src in unique_sources:
        label = src.title.strip() or src.uri
        source_lines.append(f"- {label} ({src.uri})")

    return f"{body}\n\n" + "\n".join(source_lines)
