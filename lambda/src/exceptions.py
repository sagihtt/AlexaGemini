"""Exceções de domínio da aplicação."""

from __future__ import annotations


class AssistantError(Exception):
    """Exceção base para erros controlados do assistente."""


class ConfigError(AssistantError):
    """Erro de configuração inválida ou ausente."""


class GeminiError(AssistantError):
    """Erro durante comunicação ou interpretação da resposta da API do Gemini."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class GeminiAuthError(GeminiError):
    """Falha de autenticação ou permissão (HTTP 401/403)."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message, status_code=status_code, retryable=False)


class GeminiRateLimitError(GeminiError):
    """Limite de requisições ou cota excedida (HTTP 429)."""

    def __init__(self, message: str, *, status_code: int | None = 429) -> None:
        super().__init__(message, status_code=status_code, retryable=True)


class GeminiTimeoutError(GeminiError):
    """Tempo limite excedido na chamada à API."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=None, retryable=True)


class GeminiServiceError(GeminiError):
    """Erro transitório de rede/servidor (5xx) ou payload inválido."""


class GeminiBlockedError(GeminiError):
    """Resposta bloqueada por filtros de segurança ou moderação."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=None, retryable=False)
