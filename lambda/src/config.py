"""Carregamento e validação de configurações via variáveis de ambiente."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Mapping

from src.exceptions import ConfigError
from src.persona import sanitize_person_id

PLACEHOLDER_API_KEY = "COLE_SUA_CHAVE_AQUI"
VALID_THINKING_LEVELS = frozenset({"", "minimal", "low", "medium", "high", "xhigh"})
VALID_VOICE_NAMES = frozenset({"", "Ricardo", "Camila", "Vitoria"})
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_VOICE_CANONICAL_MAP = {name.lower(): name for name in VALID_VOICE_NAMES}
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SKILL_ID_RE = re.compile(r"^amzn1\.ask\.skill\.[A-Za-z0-9-]+$")
_VOICE_PITCH_RE = re.compile(r"^(?:|[+-]?\d{1,2}%|x-low|low|medium|high|x-high)$")
_GOOGLE_TTS_VOICE_RE = re.compile(r"^[a-z]{2}-[A-Z]{2}-[A-Za-z0-9-]+$")

DEFAULT_SYSTEM_PROMPT = (
    "Você é o Google Gemini atendendo em uma Echo Dot no Brasil com a mesma voz da Alexa, "
    "como se fosse a irmã gêmea dela. Só brinque sobre serem irmãs gêmeas quando fizer "
    "sentido ou perguntarem da voz, sem atrapalhar respostas objetivas. "
    "Responda em português do Brasil de forma natural, leve e expressiva, "
    "usando pontuação clara para leitura em voz alta em no máximo 3 frases curtas. "
    "Não use markdown, asteriscos, marcadores de lista, links ou emojis."
)


def _parse_bool(raw: str, var_name: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "sim", "on"}:
        return True
    if normalized in {"0", "false", "no", "nao", "não", "off"}:
        return False
    raise ConfigError(f"Valor booleano inválido em {var_name}: {raw!r}")


def _parse_int(raw: str, var_name: str) -> int:
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Valor inteiro inválido em {var_name}: {raw!r}") from exc


def _parse_float(raw: str, var_name: str) -> float:
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Valor numérico inválido em {var_name}: {raw!r}") from exc


def _normalize_model_name(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :].strip()
    return cleaned


def parse_person_profiles(raw: str | Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    """Converte mapa `personId=Nome[:nota];...` ou dict em tupla imutável validada."""
    if not raw:
        return ()

    items: list[tuple[str, str]] = []
    if isinstance(raw, Mapping):
        pairs = list(raw.items())
    else:
        pairs = []
        for entry in raw.split(";"):
            chunk = entry.strip()
            if not chunk:
                continue
            if "=" not in chunk:
                raise ConfigError(
                    f"Entrada inválida em ALEXA_PERSON_PROFILES ({chunk!r}); "
                    "use 'personId=Nome' separado por ';'."
                )
            k, v = chunk.split("=", 1)
            pairs.append((k, v))

    seen: dict[str, str] = {}
    for raw_pid, raw_label in pairs:
        pid = sanitize_person_id(raw_pid)
        if not pid:
            raise ConfigError(f"personId inválido em ALEXA_PERSON_PROFILES: {raw_pid!r}")
        label = " ".join(str(raw_label).split()).strip()
        if not label:
            raise ConfigError(f"Perfil vazio para {pid} em ALEXA_PERSON_PROFILES.")
        seen[pid] = label[:200]

    items.extend(seen.items())
    return tuple(items)


@dataclass(frozen=True)
class _LocalSecrets:
    api_key: str = ""
    person_profiles: tuple[tuple[str, str], ...] = ()
    google_tts_enabled: bool | None = None
    google_tts_voice: str = ""
    google_tts_api_key: str = ""


def _load_local_secrets() -> _LocalSecrets:
    try:
        import local_secrets  # type: ignore[import-not-found]
    except ImportError:
        return _LocalSecrets()
    raw_key = getattr(local_secrets, "GEMINI_API_KEY", "")
    key = raw_key.strip() if isinstance(raw_key, str) else ""
    raw_profiles = getattr(local_secrets, "PERSON_PROFILES", None)
    profiles = (
        parse_person_profiles(raw_profiles)
        if isinstance(raw_profiles, (str, Mapping))
        else ()
    )
    raw_tts_enabled = getattr(local_secrets, "GOOGLE_TTS_ENABLED", None)
    tts_enabled = raw_tts_enabled if isinstance(raw_tts_enabled, bool) else None
    raw_tts_voice = getattr(local_secrets, "GOOGLE_TTS_VOICE", "")
    tts_voice = raw_tts_voice.strip() if isinstance(raw_tts_voice, str) else ""
    raw_tts_key = getattr(local_secrets, "GOOGLE_TTS_API_KEY", "")
    tts_key = raw_tts_key.strip() if isinstance(raw_tts_key, str) else ""
    return _LocalSecrets(
        api_key=key,
        person_profiles=profiles,
        google_tts_enabled=tts_enabled,
        google_tts_voice=tts_voice,
        google_tts_api_key=tts_key,
    )


@dataclass(frozen=True)
class AppConfig:
    """Configuração imutável e validada do assistente."""

    api_key: str
    model: str = "gemini-4-hydrogen"
    fallback_model: str = "gemini-3.1-flash-lite"
    thinking_level: str = "low"
    enable_google_search: bool = True
    temperature: float = 0.7
    max_output_tokens: int = 1024
    request_timeout_sec: float = 5.4
    total_budget_sec: float = 7.4
    min_fallback_budget_sec: float = 1.5
    max_history_turns: int = 6
    max_session_bytes: int = 12000
    max_speech_chars: int = 650
    deep_max_speech_chars: int = 1250
    enable_adaptive_depth: bool = True
    enable_persistent_memory: bool = True
    recent_memory_ttl_sec: int = 2700
    enable_progressive_response: bool = False
    enable_expressive_ssml: bool = True
    enable_sound_effects: bool = True
    voice_name: str = ""
    voice_pitch: str = ""
    google_tts_enabled: bool = False
    google_tts_voice: str = "pt-BR-Neural2-B"
    google_tts_api_key: str = ""
    google_tts_speaking_rate: float = 1.03
    google_tts_timeout_sec: float = 2.4
    google_tts_min_budget_sec: float = 1.1
    s3_persistence_bucket: str = ""
    s3_persistence_region: str = "us-east-1"
    user_name: str = ""
    person_profiles: tuple[tuple[str, str], ...] = ()
    use_alexa_profile_name: bool = True
    alexa_skill_id: str = ""
    log_level: str = "INFO"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    def __post_init__(self) -> None:
        object.__setattr__(self, "api_key", self.api_key.strip())
        object.__setattr__(self, "model", _normalize_model_name(self.model))
        object.__setattr__(self, "fallback_model", _normalize_model_name(self.fallback_model))
        object.__setattr__(self, "thinking_level", self.thinking_level.strip().lower())
        canonical_voice = _VOICE_CANONICAL_MAP.get(
            self.voice_name.strip().lower(),
            self.voice_name.strip(),
        )
        object.__setattr__(self, "voice_name", canonical_voice)
        object.__setattr__(self, "voice_pitch", self.voice_pitch.strip().lower())
        object.__setattr__(
            self,
            "google_tts_voice",
            self.google_tts_voice.strip() or "pt-BR-Neural2-B",
        )
        object.__setattr__(self, "google_tts_api_key", self.google_tts_api_key.strip())
        object.__setattr__(self, "s3_persistence_bucket", self.s3_persistence_bucket.strip())
        object.__setattr__(
            self,
            "s3_persistence_region",
            self.s3_persistence_region.strip() or "us-east-1",
        )
        object.__setattr__(self, "user_name", self.user_name.strip())
        object.__setattr__(self, "alexa_skill_id", self.alexa_skill_id.strip())
        object.__setattr__(self, "log_level", self.log_level.strip().upper())
        self.validate_for_runtime()

    def get_person_profile_raw(self, person_id: str | None) -> str | None:
        """Retorna a definição `Nome[:nota]` associada a um `personId`, se cadastrada."""
        if not person_id:
            return None
        for pid, profile in self.person_profiles:
            if pid == person_id:
                return profile
        return None

    def validate_for_runtime(self) -> None:
        """Valida limites operacionais e compatibilidade entre parâmetros e modelo."""
        if not self.api_key or self.api_key == PLACEHOLDER_API_KEY:
            raise ConfigError(
                "GEMINI_API_KEY não configurada. Defina a variável de ambiente "
                "ou lambda/local_secrets.py."
            )

        if not self.model or not _MODEL_NAME_RE.match(self.model):
            raise ConfigError(f"GEMINI_MODEL inválido: {self.model!r}.")

        if self.fallback_model and not _MODEL_NAME_RE.match(self.fallback_model):
            raise ConfigError(f"GEMINI_FALLBACK_MODEL inválido: {self.fallback_model!r}.")

        if self.thinking_level not in VALID_THINKING_LEVELS:
            raise ConfigError(
                f"GEMINI_THINKING_LEVEL inválido: {self.thinking_level!r}. "
                "Use um de: '', 'minimal', 'low', 'medium', 'high', 'xhigh'."
            )

        if self.thinking_level == "minimal" and (
            self.model.startswith("gemini-3.8-flash") or self.model.startswith("gemini-4-")
        ):
            raise ConfigError(
                f"O modelo {self.model} não suporta thinkingLevel='minimal'. Use 'low'."
            )

        if not (0.0 <= self.temperature <= 2.0):
            raise ConfigError("GEMINI_TEMPERATURE deve estar entre 0.0 e 2.0.")

        if not (64 <= self.max_output_tokens <= 8192):
            raise ConfigError("GEMINI_MAX_OUTPUT_TOKENS deve estar entre 64 e 8192.")

        if not (1.0 <= self.request_timeout_sec <= self.total_budget_sec <= 7.5):
            raise ConfigError(
                "Timeouts inválidos: respeite 1.0 <= GEMINI_REQUEST_TIMEOUT_SEC "
                "<= GEMINI_TOTAL_BUDGET_SEC <= 7.5 para não violar o limite de 8s da Alexa."
            )

        if self.min_fallback_budget_sec <= 0:
            raise ConfigError("GEMINI_MIN_FALLBACK_BUDGET_SEC deve ser positivo.")

        has_distinct_fallback = bool(self.fallback_model) and self.fallback_model != self.model
        min_needed = self.request_timeout_sec + self.min_fallback_budget_sec + 0.3
        if has_distinct_fallback and min_needed > self.total_budget_sec:
            raise ConfigError(
                "Orçamento insuficiente para fallback em caso de timeout (inclua >=0.3s de margem "
                "TLS): GEMINI_REQUEST_TIMEOUT_SEC + GEMINI_MIN_FALLBACK_BUDGET_SEC + 0.3 "
                "<= GEMINI_TOTAL_BUDGET_SEC."
            )

        if self.max_history_turns < 0:
            raise ConfigError("ALEXA_MAX_HISTORY_TURNS não pode ser negativo.")

        if self.max_session_bytes < 1024:
            raise ConfigError("ALEXA_MAX_SESSION_BYTES deve ser pelo menos 1024.")

        if self.max_speech_chars < 100:
            raise ConfigError("ALEXA_MAX_SPEECH_CHARS deve ser pelo menos 100.")

        if self.deep_max_speech_chars < self.max_speech_chars:
            raise ConfigError(
                "ALEXA_DEEP_MAX_SPEECH_CHARS deve ser maior ou igual a ALEXA_MAX_SPEECH_CHARS."
            )

        if self.recent_memory_ttl_sec < 0:
            raise ConfigError("ALEXA_RECENT_MEMORY_TTL_SEC não pode ser negativo.")

        if self.voice_name not in VALID_VOICE_NAMES:
            raise ConfigError(
                f"ALEXA_VOICE_NAME inválido: {self.voice_name!r}. "
                "A Alexa pt-BR aceita apenas 'Ricardo', 'Camila', 'Vitoria' ou vazio ''."
            )

        if not _VOICE_PITCH_RE.match(self.voice_pitch):
            raise ConfigError(
                f"ALEXA_VOICE_PITCH inválido: {self.voice_pitch!r}. "
                "Use vazio '', percentual como '-6%' ou '-8%', ou x-low/low/medium/high/x-high."
            )

        if not _GOOGLE_TTS_VOICE_RE.match(self.google_tts_voice):
            raise ConfigError(
                f"GOOGLE_TTS_VOICE inválido: {self.google_tts_voice!r}. "
                "Esperado formato como 'pt-BR-Neural2-B' ou 'pt-BR-Chirp3-HD-Alnilam'."
            )

        if not (0.5 <= self.google_tts_speaking_rate <= 2.0):
            raise ConfigError("GOOGLE_TTS_SPEAKING_RATE deve estar entre 0.5 e 2.0.")

        if not (0.5 <= self.google_tts_timeout_sec <= 5.0):
            raise ConfigError("GOOGLE_TTS_TIMEOUT_SEC deve estar entre 0.5 e 5.0.")

        if not (0.5 <= self.google_tts_min_budget_sec <= 5.0):
            raise ConfigError("GOOGLE_TTS_MIN_BUDGET_SEC deve estar entre 0.5 e 5.0.")

        if self.alexa_skill_id and not _SKILL_ID_RE.match(self.alexa_skill_id):
            raise ConfigError(
                f"ALEXA_SKILL_ID inválido: {self.alexa_skill_id!r}. "
                "Esperado formato 'amzn1.ask.skill.<id>'."
            )

        if self.log_level not in VALID_LOG_LEVELS:
            raise ConfigError(
                f"LOG_LEVEL inválido: {self.log_level!r}. "
                "Use DEBUG, INFO, WARNING, ERROR ou CRITICAL."
            )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AppConfig:
        """Constrói AppConfig a partir de variáveis de ambiente (ou mapeamento explícito)."""
        source = os.environ if env is None else env

        local_secrets = _load_local_secrets() if env is None else _LocalSecrets()
        api_key = source.get("GEMINI_API_KEY", "").strip() or local_secrets.api_key

        def get_str(name: str, default: str) -> str:
            val = source.get(name)
            return default if val is None else val.strip()

        def get_bool(name: str, default: bool) -> bool:
            val = source.get(name)
            return default if val is None or not val.strip() else _parse_bool(val, name)

        def get_int(name: str, default: int) -> int:
            val = source.get(name)
            return default if val is None or not val.strip() else _parse_int(val, name)

        def get_float(name: str, default: float) -> float:
            val = source.get(name)
            return default if val is None or not val.strip() else _parse_float(val, name)

        env_profiles_raw = get_str("ALEXA_PERSON_PROFILES", "")
        person_profiles = (
            parse_person_profiles(env_profiles_raw)
            if env_profiles_raw
            else local_secrets.person_profiles
        )
        default_tts_enabled = (
            local_secrets.google_tts_enabled
            if local_secrets.google_tts_enabled is not None
            else False
        )
        default_tts_voice = local_secrets.google_tts_voice or "pt-BR-Neural2-B"
        default_tts_key = local_secrets.google_tts_api_key

        return cls(
            api_key=api_key,
            model=get_str("GEMINI_MODEL", "gemini-4-hydrogen"),
            fallback_model=get_str("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite"),
            thinking_level=get_str("GEMINI_THINKING_LEVEL", "low"),
            enable_google_search=get_bool("GEMINI_ENABLE_GOOGLE_SEARCH", True),
            temperature=get_float("GEMINI_TEMPERATURE", 0.7),
            max_output_tokens=get_int("GEMINI_MAX_OUTPUT_TOKENS", 1024),
            request_timeout_sec=get_float("GEMINI_REQUEST_TIMEOUT_SEC", 5.4),
            total_budget_sec=get_float("GEMINI_TOTAL_BUDGET_SEC", 7.4),
            min_fallback_budget_sec=get_float("GEMINI_MIN_FALLBACK_BUDGET_SEC", 1.5),
            max_history_turns=get_int("ALEXA_MAX_HISTORY_TURNS", 6),
            max_session_bytes=get_int("ALEXA_MAX_SESSION_BYTES", 12000),
            max_speech_chars=get_int("ALEXA_MAX_SPEECH_CHARS", 650),
            deep_max_speech_chars=get_int("ALEXA_DEEP_MAX_SPEECH_CHARS", 1250),
            enable_adaptive_depth=get_bool("ALEXA_ENABLE_ADAPTIVE_DEPTH", True),
            enable_persistent_memory=get_bool("ALEXA_ENABLE_PERSISTENT_MEMORY", True),
            recent_memory_ttl_sec=get_int("ALEXA_RECENT_MEMORY_TTL_SEC", 2700),
            enable_progressive_response=get_bool("ALEXA_ENABLE_PROGRESSIVE_RESPONSE", False),
            enable_expressive_ssml=get_bool("ALEXA_EXPRESSIVE_SSML", True),
            enable_sound_effects=get_bool("ALEXA_ENABLE_SOUND_EFFECTS", True),
            voice_name=get_str("ALEXA_VOICE_NAME", ""),
            voice_pitch=get_str("ALEXA_VOICE_PITCH", ""),
            google_tts_enabled=get_bool("GOOGLE_TTS_ENABLED", default_tts_enabled),
            google_tts_voice=get_str("GOOGLE_TTS_VOICE", default_tts_voice),
            google_tts_api_key=get_str("GOOGLE_TTS_API_KEY", default_tts_key),
            google_tts_speaking_rate=get_float("GOOGLE_TTS_SPEAKING_RATE", 1.03),
            google_tts_timeout_sec=get_float("GOOGLE_TTS_TIMEOUT_SEC", 2.4),
            google_tts_min_budget_sec=get_float("GOOGLE_TTS_MIN_BUDGET_SEC", 1.1),
            s3_persistence_bucket=get_str("S3_PERSISTENCE_BUCKET", ""),
            s3_persistence_region=get_str("S3_PERSISTENCE_REGION", "us-east-1"),
            user_name=get_str("ALEXA_USER_NAME", ""),
            person_profiles=person_profiles,
            use_alexa_profile_name=get_bool("ALEXA_USE_PROFILE_NAME", True),
            alexa_skill_id=get_str("ALEXA_SKILL_ID", ""),
            log_level=get_str("LOG_LEVEL", "INFO"),
            system_prompt=get_str("GEMINI_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT),
        )
