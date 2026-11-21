"""Carregamento e validação de configurações via variáveis de ambiente."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from src.exceptions import ConfigError

PLACEHOLDER_API_KEY = "COLE_SUA_CHAVE_AQUI"
VALID_THINKING_LEVELS = frozenset({"", "minimal", "low", "medium", "high", "xhigh"})
VALID_VOICE_NAMES = frozenset({"", "Ricardo", "Camila", "Vitoria"})

DEFAULT_SYSTEM_PROMPT = (
    "Você é o Google Gemini atendendo em uma Echo Dot no Brasil a convite da Alexa. "
    "Responda em português do Brasil de forma natural, leve e direta, "
    "em no máximo 3 frases curtas adequadas para leitura em voz alta. "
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


def _load_local_secret() -> str:
    try:
        import local_secrets  # type: ignore[import-not-found]
    except ImportError:
        return ""
    value = getattr(local_secrets, "GEMINI_API_KEY", "")
    return value.strip() if isinstance(value, str) else ""


@dataclass(frozen=True)
class AppConfig:
    """Configuração imutável e validada do assistente."""

    api_key: str
    model: str = "gemini-4-hydrogen"
    fallback_model: str = "gemini-3.1-flash-lite"
    thinking_level: str = "low"
    enable_google_search: bool = True
    temperature: float = 0.7
    max_output_tokens: int = 512
    request_timeout_sec: float = 5.5
    total_budget_sec: float = 6.8
    min_fallback_budget_sec: float = 1.8
    max_history_turns: int = 6
    max_session_bytes: int = 12000
    max_speech_chars: int = 650
    enable_progressive_response: bool = False
    voice_name: str = "Ricardo"
    user_name: str = ""
    use_alexa_profile_name: bool = True
    log_level: str = "INFO"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    def __post_init__(self) -> None:
        self.validate_for_runtime()

    def validate_for_runtime(self) -> None:
        """Valida limites operacionais e compatibilidade entre parâmetros e modelo."""
        cleaned_key = self.api_key.strip()
        if not cleaned_key or cleaned_key == PLACEHOLDER_API_KEY:
            raise ConfigError(
                "GEMINI_API_KEY não configurada. Defina a variável de ambiente ou lambda/local_secrets.py."
            )

        if not self.model.strip():
            raise ConfigError("GEMINI_MODEL não pode estar vazio.")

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
            raise ConfigError("min_fallback_budget_sec deve ser positivo.")

        if self.max_history_turns < 0:
            raise ConfigError("ALEXA_MAX_HISTORY_TURNS não pode ser negativo.")

        if self.max_session_bytes < 1024:
            raise ConfigError("ALEXA_MAX_SESSION_BYTES deve ser pelo menos 1024.")

        if self.max_speech_chars < 100:
            raise ConfigError("ALEXA_MAX_SPEECH_CHARS deve ser pelo menos 100.")

        if self.voice_name not in VALID_VOICE_NAMES:
            raise ConfigError(
                f"ALEXA_VOICE_NAME inválido: {self.voice_name!r}. "
                "A Alexa pt-BR aceita apenas 'Ricardo', 'Camila', 'Vitoria' ou vazio ''."
            )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AppConfig:
        """Constrói AppConfig a partir de variáveis de ambiente (ou mapeamento explícito)."""
        source = os.environ if env is None else env

        api_key = source.get("GEMINI_API_KEY", "").strip()
        if not api_key and env is None:
            api_key = _load_local_secret()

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

        return cls(
            api_key=api_key,
            model=get_str("GEMINI_MODEL", "gemini-4-hydrogen"),
            fallback_model=get_str("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite"),
            thinking_level=get_str("GEMINI_THINKING_LEVEL", "low").lower(),
            enable_google_search=get_bool("GEMINI_ENABLE_GOOGLE_SEARCH", True),
            temperature=get_float("GEMINI_TEMPERATURE", 0.7),
            max_output_tokens=get_int("GEMINI_MAX_OUTPUT_TOKENS", 512),
            request_timeout_sec=get_float("GEMINI_REQUEST_TIMEOUT_SEC", 5.5),
            total_budget_sec=get_float("GEMINI_TOTAL_BUDGET_SEC", 6.8),
            max_history_turns=get_int("ALEXA_MAX_HISTORY_TURNS", 6),
            max_session_bytes=get_int("ALEXA_MAX_SESSION_BYTES", 12000),
            max_speech_chars=get_int("ALEXA_MAX_SPEECH_CHARS", 650),
            enable_progressive_response=get_bool("ALEXA_ENABLE_PROGRESSIVE_RESPONSE", False),
            voice_name=get_str("ALEXA_VOICE_NAME", "Ricardo"),
            user_name=get_str("ALEXA_USER_NAME", ""),
            use_alexa_profile_name=get_bool("ALEXA_USE_PROFILE_NAME", True),
            log_level=get_str("LOG_LEVEL", "INFO").upper(),
            system_prompt=get_str("GEMINI_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT),
        )
