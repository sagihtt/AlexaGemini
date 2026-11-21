"""Cliente HTTP REST para a API do Google Gemini com fallback automático."""

from __future__ import annotations

import json
import logging
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from src.config import AppConfig
from src.exceptions import (
    GeminiAuthError,
    GeminiBlockedError,
    GeminiError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from src.models import GeminiResponse, GroundingSource, Turn
from src.observability import redact_secrets

logger = logging.getLogger("alexa_gemini.client")

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_BLOCK_FINISH_REASONS = frozenset({"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"})


@dataclass(frozen=True)
class HttpResponse:
    """Resposta HTTP crua retornada pelo transporte."""

    status_code: int
    body: str


class HttpTransport(Protocol):
    """Contrato de transporte HTTP para permitir injeção de dublês em testes."""

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_sec: float,
    ) -> HttpResponse: ...


class UrllibHttpTransport:
    """Implementação padrão de transporte HTTP usando apenas urllib da stdlib."""

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_sec: float,
    ) -> HttpResponse:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url=url,
            data=encoded,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_sec) as response:
                body = response.read().decode("utf-8", errors="replace")
                return HttpResponse(status_code=response.status, body=body)
        except urllib.error.HTTPError as exc:
            # HTTPError herda de URLError; precisa ser tratado antes.
            body = exc.read().decode("utf-8", errors="replace")
            return HttpResponse(status_code=exc.code, body=body)
        except (socket.timeout, TimeoutError) as exc:
            raise GeminiTimeoutError("Tempo limite atingido na requisição ao Gemini.") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise GeminiTimeoutError("Tempo limite de rede na requisição ao Gemini.") from exc
            raise GeminiServiceError(
                f"Falha de rede ao consultar Gemini: {redact_secrets(str(exc.reason))}",
                retryable=True,
            ) from exc


def _extract_error_message(body: str) -> str:
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
            msg = parsed["error"].get("message")
            if isinstance(msg, str) and msg.strip():
                return redact_secrets(msg.strip())
    except json.JSONDecodeError:
        pass
    return redact_secrets(body[:200].strip()) or "Erro desconhecido na API do Gemini."


def _extract_grounding_sources(candidate: dict[str, Any]) -> tuple[GroundingSource, ...]:
    grounding_meta = candidate.get("groundingMetadata")
    if not isinstance(grounding_meta, dict):
        return ()

    chunks = grounding_meta.get("groundingChunks")
    if not isinstance(chunks, list):
        return ()

    sources: list[GroundingSource] = []
    seen_uris: set[str] = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        web = chunk.get("web")
        if not isinstance(web, dict):
            continue
        uri = web.get("uri")
        title = web.get("title")
        if isinstance(uri, str) and uri.strip() and uri not in seen_uris:
            seen_uris.add(uri)
            sources.append(
                GroundingSource(
                    title=title.strip() if isinstance(title, str) and title.strip() else uri,
                    uri=uri.strip(),
                )
            )
    return tuple(sources)


def _extract_token_counts(payload: dict[str, Any]) -> tuple[int | None, int | None]:
    usage = payload.get("usageMetadata")
    if not isinstance(usage, dict):
        return None, None
    prompt_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    return (
        prompt_tokens if isinstance(prompt_tokens, int) else None,
        output_tokens if isinstance(output_tokens, int) else None,
    )


class GeminiClient:
    """Orquestra chamadas generateContent com orçamento de tempo e fallback."""

    def __init__(
        self,
        config: AppConfig,
        transport: HttpTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._transport = transport or UrllibHttpTransport()
        self._clock = clock

    def generate_reply(self, user_text: str, history: Sequence[Turn]) -> GeminiResponse:
        """Gera resposta no modelo principal e aciona fallback dentro do orçamento."""
        deadline = self._clock() + self._config.total_budget_sec
        primary_timeout = min(self._config.request_timeout_sec, self._remaining_sec(deadline))
        if primary_timeout <= 0.1:
            raise GeminiTimeoutError("Orçamento de tempo esgotado antes da chamada principal.")

        try:
            return self._invoke_model(
                model=self._config.model,
                user_text=user_text,
                history=history,
                timeout_sec=primary_timeout,
                include_thinking=bool(self._config.thinking_level),
                enable_search=self._config.enable_google_search,
                fallback_used=False,
            )
        except GeminiError as exc:
            remaining = self._remaining_sec(deadline)
            can_fallback = (
                exc.retryable
                and bool(self._config.fallback_model)
                and self._config.fallback_model != self._config.model
                and remaining >= self._config.min_fallback_budget_sec
            )
            if not can_fallback:
                raise

            logger.warning(
                "Acionando fallback após falha no modelo principal.",
                extra={
                    "primary_model": self._config.model,
                    "fallback_model": self._config.fallback_model,
                    "reason": str(exc),
                    "remaining_sec": round(remaining, 3),
                },
            )
            return self._invoke_model(
                model=self._config.fallback_model,
                user_text=user_text,
                history=history,
                timeout_sec=min(self._config.request_timeout_sec, remaining),
                include_thinking=False,
                enable_search=False,
                fallback_used=True,
            )

    def _remaining_sec(self, deadline: float) -> float:
        return deadline - self._clock()

    def _build_payload(
        self,
        *,
        user_text: str,
        history: Sequence[Turn],
        include_thinking: bool,
        enable_search: bool,
    ) -> dict[str, Any]:
        contents = [turn.to_gemini_dict() for turn in history]
        contents.append({"role": "user", "parts": [{"text": user_text}]})

        generation_config: dict[str, Any] = {
            "maxOutputTokens": self._config.max_output_tokens,
            "temperature": self._config.temperature,
        }
        if include_thinking and self._config.thinking_level:
            generation_config["thinkingConfig"] = {"thinkingLevel": self._config.thinking_level}

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": self._config.system_prompt}]},
            "contents": contents,
            "generationConfig": generation_config,
        }
        if enable_search:
            payload["tools"] = [{"google_search": {}}]

        return payload

    def _invoke_model(
        self,
        *,
        model: str,
        user_text: str,
        history: Sequence[Turn],
        timeout_sec: float,
        include_thinking: bool,
        enable_search: bool,
        fallback_used: bool,
    ) -> GeminiResponse:
        url = f"{GEMINI_API_BASE_URL}/{model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._config.api_key,
        }
        payload = self._build_payload(
            user_text=user_text,
            history=history,
            include_thinking=include_thinking,
            enable_search=enable_search,
        )

        started = self._clock()
        http_response = self._transport.post_json(
            url=url,
            headers=headers,
            payload=payload,
            timeout_sec=timeout_sec,
        )
        latency_ms = max(0, int((self._clock() - started) * 1000))

        self._raise_for_status(http_response)
        response = self._parse_response(
            body=http_response.body,
            model=model,
            latency_ms=latency_ms,
            fallback_used=fallback_used,
        )

        logger.info(
            "Resposta gerada pelo Gemini.",
            extra={
                "model_used": response.model_used,
                "latency_ms": response.latency_ms,
                "fallback_used": response.fallback_used,
                "grounded": bool(response.sources),
                "source_count": len(response.sources),
                "prompt_tokens": response.prompt_tokens,
                "output_tokens": response.output_tokens,
            },
        )
        return response

    def _raise_for_status(self, response: HttpResponse) -> None:
        code = response.status_code
        if 200 <= code < 300:
            return

        detail = _extract_error_message(response.body)
        if code in (401, 403):
            raise GeminiAuthError(f"Falha de autenticação no Gemini ({code}): {detail}", status_code=code)
        if code == 429:
            raise GeminiRateLimitError(f"Limite de cota/requisições ({code}): {detail}", status_code=code)
        if code == 404:
            raise GeminiServiceError(
                f"Modelo não encontrado ({code}): {detail}",
                status_code=code,
                retryable=True,
            )
        if 400 <= code < 500:
            raise GeminiServiceError(
                f"Requisição inválida ao Gemini ({code}): {detail}",
                status_code=code,
                retryable=False,
            )
        raise GeminiServiceError(
            f"Indisponibilidade no serviço Gemini ({code}): {detail}",
            status_code=code,
            retryable=True,
        )

    def _parse_response(
        self,
        *,
        body: str,
        model: str,
        latency_ms: int,
        fallback_used: bool,
    ) -> GeminiResponse:
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise GeminiServiceError(
                "Resposta JSON malformada recebida da API do Gemini.",
                retryable=True,
            ) from exc

        if not isinstance(data, dict):
            raise GeminiServiceError("Estrutura inesperada na resposta do Gemini.", retryable=True)

        prompt_feedback = data.get("promptFeedback")
        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
            raise GeminiBlockedError("Prompt bloqueado pelas diretrizes de segurança do Gemini.")

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise GeminiServiceError("API do Gemini retornou lista de candidatos vazia.", retryable=True)

        first = candidates[0]
        if not isinstance(first, dict):
            raise GeminiServiceError("Candidato inválido na resposta do Gemini.", retryable=True)

        finish_reason = first.get("finishReason")
        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        parts = content.get("parts") if isinstance(content.get("parts"), list) else []

        text_segments: list[str] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought") is True:
                continue
            segment = part.get("text")
            if isinstance(segment, str) and segment.strip():
                text_segments.append(segment.strip())

        combined_text = " ".join(text_segments).strip()
        if not combined_text:
            if finish_reason in _BLOCK_FINISH_REASONS:
                raise GeminiBlockedError(f"Resposta bloqueada pelo filtro ({finish_reason}).")
            raise GeminiServiceError("Gemini não retornou conteúdo textual útil.", retryable=True)

        sources = _extract_grounding_sources(first)
        prompt_tokens, output_tokens = _extract_token_counts(data)
        return GeminiResponse(
            text=combined_text,
            model_used=model,
            latency_ms=latency_ms,
            fallback_used=fallback_used,
            sources=sources,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
        )
