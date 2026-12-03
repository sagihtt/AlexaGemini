"""Sanitização, truncamento inteligente, escape XML e voz/nome SSML da Alexa."""

from __future__ import annotations

import re
from typing import Sequence
from xml.sax.saxutils import escape

from src.models import GroundingSource, PersonalizedMessage, SpeakerIdentity
from src.persona import sanitize_person_id, sanitize_user_name

MAX_ALEXA_CARD_CHARS = 7500
SFX_LAUNCH = "soundbank://soundlibrary/ui/gameshow/amzn_ui_sfx_gameshow_neutral_response_01"
SFX_CLEAR = "soundbank://soundlibrary/scifi/amzn_sfx_scifi_radar_high_ping_01"
SFX_EXIT = "soundbank://soundlibrary/ui/gameshow/amzn_ui_sfx_gameshow_neutral_response_01"

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\n?")
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((https?://[^)]+)\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_URL_RE = re.compile(r"https?://[^\s)]+")
_EMPTY_PARENS_RE = re.compile(r"\(\s*\)")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+", re.MULTILINE)
_PAIRED_MD_RE = re.compile(r"(\*\*|__|~~)(.+?)\1|(?<!\w)(\*|_)(.+?)\3(?!\w)|`([^`]+)`")
_STRAY_MD_SPEECH_RE = re.compile(r"[*`]")
_EMOJI_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\U00002300-\U000023FF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0000FE0F"
    "\U0000200D"
    "]+",
    flags=re.UNICODE,
)
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_ALL_WHITESPACE_RE = re.compile(r"\s+")
_INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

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


def _strip_paired_markdown(text: str) -> str:
    previous = None
    current = text
    while previous != current:
        previous = current
        current = _PAIRED_MD_RE.sub(
            lambda m: m.group(2) or m.group(4) or m.group(5) or "",
            current,
        )
    return current


def _clean_markdown_text(
    text: str,
    *,
    preserve_newlines: bool,
    drop_code_blocks: bool,
) -> str:
    sanitized = _INVALID_XML_CHARS_RE.sub("", text)
    cleaned = (
        _CODE_BLOCK_RE.sub(" ", sanitized) if drop_code_blocks else _FENCE_RE.sub("", sanitized)
    )
    cleaned = _MD_IMAGE_RE.sub(r"\1", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _EMPTY_PARENS_RE.sub("", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _BLOCKQUOTE_RE.sub("", cleaned)
    cleaned = _LIST_PREFIX_RE.sub("", cleaned)
    cleaned = _strip_paired_markdown(cleaned)
    cleaned = _STRAY_MD_SPEECH_RE.sub("", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)

    if preserve_newlines:
        lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in cleaned.splitlines()]
        joined = "\n".join(line for line in lines if line)
        return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()

    return _ALL_WHITESPACE_RE.sub(" ", cleaned).strip()


def strip_markdown(text: str) -> str:
    """Remove marcações visuais, blocos de código, URLs e emojis para leitura em voz."""
    return _clean_markdown_text(text, preserve_newlines=False, drop_code_blocks=True)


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
    if (
        escaped_text.startswith("<voice ")
        and escaped_text.endswith("</voice>")
        and "</voice>" not in escaped_text[7:-8]
    ):
        return escaped_text
    safe_voice = escape(voice_name.strip(), {'"': "&quot;"})
    return f'<voice name="{safe_voice}">{escaped_text}</voice>'


def wrap_ssml_speak(ssml_body: str) -> str:
    """Envolve o conteúdo SSML na tag raiz <speak> de forma idempotente."""
    cleaned = ssml_body.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("<speak>") and cleaned.endswith("</speak>"):
        return cleaned
    return f"<speak>{cleaned}</speak>"


def build_audio_tag(sound_uri: str) -> str:
    """Gera a tag SSML <audio> para URI da Sound Library ou URL HTTPS pré-assinada."""
    cleaned = sound_uri.strip()
    if not cleaned:
        return ""
    escaped_uri = escape(cleaned, {'"': "&quot;"})
    return f'<audio src="{escaped_uri}"/>'


def attach_sound_effect(
    ssml_body: str,
    *,
    prefix_sound: str = "",
    suffix_sound: str = "",
) -> str:
    """Anexa efeitos sonoros fora de <voice> sem alterar o texto nem cartões."""
    cleaned = ssml_body.strip()
    if not cleaned:
        return ""
    prefix = build_audio_tag(prefix_sound)
    suffix = build_audio_tag(suffix_sound)
    return f"{prefix}{cleaned}{suffix}"


def _split_sentences(text: str) -> list[str]:
    """Divide texto já escapado em frases preservando tags XML, números e abreviações."""
    sentences: list[str] = []
    start = 0
    in_tag = False
    length = len(text)

    for idx, ch in enumerate(text):
        if ch == "<":
            in_tag = True
            continue
        if ch == ">":
            in_tag = False
            continue
        if not in_tag and _is_sentence_boundary(text, idx):
            segment = text[start : idx + 1].strip()
            if segment:
                sentences.append(segment)
            start = idx + 1

    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences if sentences or not length else []


def apply_expressive_ssml(escaped_text: str, *, base_pitch: str = "") -> str:
    """Adiciona prosódia leve para perguntas/exclamações e pausas entre frases."""
    cleaned = escaped_text.strip()
    if not cleaned:
        return ""

    pitch = base_pitch.strip().lower()
    styled_parts: list[str] = []
    for sentence in _split_sentences(cleaned):
        if sentence.endswith("!"):
            exclaim_pitch = pitch or "+4%"
            styled_parts.append(
                f'<prosody pitch="{exclaim_pitch}" rate="104%">{sentence}</prosody>'
            )
        elif sentence.endswith("?"):
            question_pitch = pitch or "+3%"
            styled_parts.append(
                f'<prosody pitch="{question_pitch}" rate="101%">{sentence}</prosody>'
            )
        elif pitch:
            styled_parts.append(f'<prosody pitch="{pitch}">{sentence}</prosody>')
        else:
            styled_parts.append(sentence)

    return '<break time="220ms"/>'.join(styled_parts)


def _apply_speech_style(
    escaped_text: str,
    *,
    expressive: bool = False,
    voice_pitch: str = "",
) -> str:
    cleaned = escaped_text.strip()
    if not cleaned:
        return ""
    pitch = voice_pitch.strip().lower()
    if expressive:
        return apply_expressive_ssml(cleaned, base_pitch=pitch)
    if pitch:
        return f'<prosody pitch="{pitch}">{cleaned}</prosody>'
    return cleaned


def format_plain_for_speech(
    text: str,
    voice_name: str = "",
    *,
    expressive: bool = False,
    voice_pitch: str = "",
) -> str:
    """Escapa texto simples para SSML e aplica entonação e voz configurada."""
    sanitized = _INVALID_XML_CHARS_RE.sub("", text)
    cleaned = _ALL_WHITESPACE_RE.sub(" ", sanitized).strip()
    if not cleaned:
        return ""
    body = _apply_speech_style(escape(cleaned), expressive=expressive, voice_pitch=voice_pitch)
    return wrap_ssml_voice(body, voice_name=voice_name)


def render_personalized_ssml(
    message: PersonalizedMessage,
    speaker: SpeakerIdentity | None = None,
    *,
    voice_name: str = "",
    expressive: bool = False,
    voice_pitch: str = "",
) -> str:
    """Renderiza fala SSML priorizando <alexa:name> por Voice ID e depois nome fixo."""
    person_id = sanitize_person_id(speaker.person_id) if speaker else None
    if person_id:
        name_tag = f'<alexa:name type="first" personId="{person_id}"/>'
        sanitized_template = _INVALID_XML_CHARS_RE.sub("", message.named_template)
        normalized_template = _ALL_WHITESPACE_RE.sub(" ", sanitized_template).strip()
        segments = [escape(part) for part in normalized_template.split("{name}")]
        body = name_tag.join(segments)
        body = _apply_speech_style(body, expressive=expressive, voice_pitch=voice_pitch)
        return wrap_ssml_voice(body, voice_name=voice_name)

    display_name = sanitize_user_name(speaker.display_name) if speaker else None
    if display_name:
        return format_plain_for_speech(
            message.named_template.format(name=display_name),
            voice_name=voice_name,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )

    return format_plain_for_speech(
        message.generic_text,
        voice_name=voice_name,
        expressive=expressive,
        voice_pitch=voice_pitch,
    )


def render_personalized_card(
    message: PersonalizedMessage,
    speaker: SpeakerIdentity | None = None,
) -> str:
    """Renderiza texto simples para SimpleCard sem tags SSML nem <alexa:name>."""
    display_name = sanitize_user_name(speaker.display_name) if speaker else None
    if display_name:
        rendered = message.named_template.format(name=display_name)
        return _ALL_WHITESPACE_RE.sub(" ", rendered).strip()
    return _ALL_WHITESPACE_RE.sub(" ", message.generic_text).strip()


def format_for_alexa_speech(
    text: str,
    max_chars: int = 650,
    voice_name: str = "",
    *,
    expressive: bool = False,
    voice_pitch: str = "",
) -> str:
    """Prepara a resposta do Gemini para o motor TTS/SSML da Alexa."""
    plain = strip_markdown(text)
    if not plain:
        return format_plain_for_speech(
            "Não encontrei uma resposta para isso.",
            voice_name=voice_name,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )
    shortened = truncate_smart(plain, max_chars=max_chars)
    body = _apply_speech_style(escape(shortened), expressive=expressive, voice_pitch=voice_pitch)
    return wrap_ssml_voice(body, voice_name=voice_name)


def format_for_card(
    text: str,
    sources: Sequence[GroundingSource] = (),
    max_chars: int = MAX_ALEXA_CARD_CHARS,
) -> str:
    """Formata o texto e até 3 fontes citadas respeitando o teto do app Alexa."""
    body = _clean_markdown_text(text, preserve_newlines=True, drop_code_blocks=False)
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

    footer = ""
    if unique_sources:
        source_lines = ["Fontes:"]
        for src in unique_sources:
            label = src.title.strip() or src.uri
            source_lines.append(f"- {label} ({src.uri})")
        footer = "\n\n" + "\n".join(source_lines)

    if max_chars > 0 and len(body) + len(footer) > max_chars:
        allowed_body = max(64, max_chars - len(footer) - 3)
        body = body[:allowed_body].rstrip() + "..."

    return f"{body}{footer}"
