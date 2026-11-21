"""Sanitização, truncamento inteligente, escape XML e voz/nome SSML da Alexa."""

from __future__ import annotations

import re
from collections.abc import Sequence
from xml.sax.saxutils import escape

from src.models import GroundingSource, PersonalizedMessage, SpeakerIdentity
from src.persona import sanitize_person_id, sanitize_user_name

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

_ABBREVIATIONS = frozenset(
    {
        "dr",
        "dra",
        "sr",
        "sra",
        "srta",
        "prof",
        "profa",
        "av",
        "etc",
        "ex",
        "obs",
        "pag",
        "pág",
        "num",
        "núm",
        "tel",
        "min",
        "seg",
        "aprox",
        "r$",
    }
)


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


def _is_sentence_boundary(text: str, index: int) -> bool:
    """Verifica se o caractere em `index` encerra uma frase real (não número ou abreviação)."""
    ch = text[index]
    if ch not in ".!?":
        return False

    if index + 1 < len(text) and not text[index + 1].isspace():
        return False

    if ch == ".":
        start = index - 1
        while start >= 0 and not text[start].isspace():
            start -= 1
        prev_token = text[start + 1 : index].lstrip("([{\"'")
        if not prev_token:
            return False
        if prev_token.lower() in _ABBREVIATIONS:
            return False
        if len(prev_token) == 1 and prev_token.isupper():
            return False

    return True


def truncate_smart(text: str, max_chars: int) -> str:
    """Corta o texto preferindo fim de frase real ou fronteira de palavra."""
    normalized = _ALL_WHITESPACE_RE.sub(" ", text).strip()
    if max_chars <= 0 or len(normalized) <= max_chars:
        return normalized

    min_sentence_idx = int(max_chars * 0.4)
    upper_idx = min(max_chars - 1, len(normalized) - 1)
    for idx in range(upper_idx, min_sentence_idx - 1, -1):
        if _is_sentence_boundary(normalized, idx):
            return normalized[: idx + 1].strip()

    budget = max(1, max_chars - 1)
    cut_window = normalized[:budget]
    if budget < len(normalized) and normalized[budget].isspace():
        word_cut = cut_window.rstrip(" ,;:-.")
        if word_cut:
            return f"{word_cut}."

    if " " in cut_window:
        word_cut = cut_window.rsplit(" ", 1)[0].rstrip(" ,;:-.")
        if len(word_cut) >= int(max_chars * 0.2):
            return f"{word_cut}."

    return f"{cut_window.rstrip(' ,;:-.')}."


def wrap_ssml_voice(escaped_text: str, voice_name: str = "") -> str:
    """Envolve texto já escapado com a tag SSML <voice> de forma idempotente."""
    if not voice_name or not escaped_text:
        return escaped_text
    if escaped_text.startswith("<voice ") and escaped_text.endswith("</voice>"):
        return escaped_text
    return f'<voice name="{voice_name}">{escaped_text}</voice>'


def wrap_ssml_speak(ssml_body: str) -> str:
    """Envolve o conteúdo SSML na tag raiz <speak> de forma idempotente."""
    cleaned = ssml_body.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("<speak>") and cleaned.endswith("</speak>"):
        return cleaned
    return f"<speak>{cleaned}</speak>"


def format_plain_for_speech(text: str, voice_name: str = "") -> str:
    """Escapa texto simples para SSML e aplica a voz configurada."""
    cleaned = _ALL_WHITESPACE_RE.sub(" ", text).strip()
    if not cleaned:
        return ""
    return wrap_ssml_voice(escape(cleaned), voice_name=voice_name)


def render_personalized_ssml(
    message: PersonalizedMessage,
    speaker: SpeakerIdentity | None = None,
    *,
    voice_name: str = "",
) -> str:
    """Renderiza fala SSML priorizando <alexa:name> por Voice ID e depois nome fixo."""
    person_id = sanitize_person_id(speaker.person_id) if speaker else None
    if person_id:
        name_tag = f'<alexa:name type="first" personId="{person_id}"/>'
        normalized_template = _ALL_WHITESPACE_RE.sub(" ", message.named_template).strip()
        segments = [escape(part) for part in normalized_template.split("{name}")]
        return wrap_ssml_voice(name_tag.join(segments), voice_name=voice_name)

    display_name = sanitize_user_name(speaker.display_name) if speaker else None
    if display_name:
        return format_plain_for_speech(
            message.named_template.format(name=display_name),
            voice_name=voice_name,
        )

    return format_plain_for_speech(message.generic_text, voice_name=voice_name)


def render_personalized_card(
    message: PersonalizedMessage,
    speaker: SpeakerIdentity | None = None,
) -> str:
    """Renderiza texto simples para SimpleCard sem tags SSML nem <alexa:name>."""
    display_name = sanitize_user_name(speaker.display_name) if speaker else None
    if display_name:
        return _ALL_WHITESPACE_RE.sub(" ", message.named_template.format(name=display_name)).strip()
    return _ALL_WHITESPACE_RE.sub(" ", message.generic_text).strip()


def format_for_alexa_speech(text: str, max_chars: int = 650, voice_name: str = "") -> str:
    """Prepara a resposta do Gemini para o motor TTS/SSML da Alexa."""
    plain = strip_markdown(text)
    if not plain:
        return format_plain_for_speech(
            "Não encontrei uma resposta para isso.",
            voice_name=voice_name,
        )
    shortened = truncate_smart(plain, max_chars=max_chars)
    return wrap_ssml_voice(escape(shortened), voice_name=voice_name)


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
