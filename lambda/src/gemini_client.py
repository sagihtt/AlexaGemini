"""Cliente HTTP REST para a API do Google Gemini com fallback automático."""

from __future__ import annotations

import http.client
import json
import logging
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol, Sequence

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
from src.persona import sanitize_user_name

logger = logging.getLogger("alexa_gemini.client")

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
BRAZIL_TZ = timezone(timedelta(hours=-3))
_WEEKDAYS_PT = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)
_BLOCK_FINISH_REASONS = frozenset(
    {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}
)


def _day_period_pt(hour: int) -> str:
    if hour < 6:
        return "madrugada"
    if hour < 12:
        return "manhã"
    if hour < 18:
        return "tarde"
    return "noite"


def _default_now_brazil() -> datetime:
    return datetime.now(BRAZIL_TZ)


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
        except (socket.timeout, TimeoutError) as exc:  # noqa: UP041
            raise GeminiTimeoutError("Tempo limite atingido na requisição ao Gemini.") from exc
        except ssl.SSLError as exc:
            if "timed out" in str(exc).lower():
                raise GeminiTimeoutError("Tempo limite TLS/SSL na requisição ao Gemini.") from exc
            raise GeminiServiceError(
                f"Falha TLS ao consultar Gemini: {redact_secrets(str(exc))}",
                retryable=True,
            ) from exc
        except http.client.HTTPException as exc:
            raise GeminiServiceError(
                f"Falha HTTP ao ler resposta do Gemini: {redact_secrets(str(exc))}",
                retryable=True,
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise GeminiTimeoutError("Tempo limite de rede na requisição ao Gemini.") from exc
            raise GeminiServiceError(
                f"Falha de rede ao consultar Gemini: {redact_secrets(str(exc.reason))}",
                retryable=True,
            ) from exc


_SHARED_POOL: Any = None


def _get_shared_pool() -> Any:
    global _SHARED_POOL
    if _SHARED_POOL is None:
        import urllib3

        _SHARED_POOL = urllib3.PoolManager(num_pools=4, maxsize=4, retries=False)
    return _SHARED_POOL


class PooledHttpTransport:
    """Transporte HTTP com keep-alive TLS via urllib3 (ou fallback stdlib urllib)."""

    def __init__(self, pool_manager: Any = None) -> None:
        self._pool = pool_manager
        self._fallback: UrllibHttpTransport | None = None

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_sec: float,
    ) -> HttpResponse:
        try:
            import urllib3
        except ImportError:
            if self._fallback is None:
                self._fallback = UrllibHttpTransport()
            return self._fallback.post_json(url, headers, payload, timeout_sec)

        pool = self._pool if self._pool is not None else _get_shared_pool()
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        connect_timeout = min(2.5, max(0.2, timeout_sec))
        timeout_cfg = urllib3.Timeout(connect=connect_timeout, read=timeout_sec)

        try:
            response = pool.request(
                "POST",
                url,
                body=encoded,
                headers=headers,
                timeout=timeout_cfg,
                retries=False,
                preload_content=True,
            )
            body = response.data.decode("utf-8", errors="replace")
            return HttpResponse(status_code=int(response.status), body=body)
        except (
            urllib3.exceptions.TimeoutError,
            socket.timeout,
            TimeoutError,
        ) as exc:  # noqa: UP041
            raise GeminiTimeoutError("Tempo limite atingido na requisição ao Gemini.") from exc
        except (urllib3.exceptions.SSLError, ssl.SSLError) as exc:
            if "timed out" in str(exc).lower():
                raise GeminiTimeoutError("Tempo limite TLS/SSL na requisição ao Gemini.") from exc
            raise GeminiServiceError(
                f"Falha TLS ao consultar Gemini: {redact_secrets(str(exc))}",
                retryable=True,
            ) from exc
        except (urllib3.exceptions.HTTPError, http.client.HTTPException, OSError) as exc:
            if "timed out" in str(exc).lower():
                raise GeminiTimeoutError("Tempo limite de rede na requisição ao Gemini.") from exc
            raise GeminiServiceError(
                f"Falha de rede ao consultar Gemini: {redact_secrets(str(exc))}",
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


def _extract_token_counts(
    payload: dict[str, Any],
) -> tuple[int | None, int | None, int | None]:
    usage = payload.get("usageMetadata")
    if not isinstance(usage, dict):
        return None, None, None
    prompt_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    thoughts_tokens = usage.get("thoughtsTokenCount")
    return (
        prompt_tokens if isinstance(prompt_tokens, int) else None,
        output_tokens if isinstance(output_tokens, int) else None,
        thoughts_tokens if isinstance(thoughts_tokens, int) else None,
    )


class GeminiClient:
    """Orquestra chamadas generateContent com orçamento de tempo e fallback."""

    def __init__(
        self,
        config: AppConfig,
        transport: HttpTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] = _default_now_brazil,
    ) -> None:
        self._config = config
        self._transport = transport or PooledHttpTransport()
        self._clock = clock
        self._now_fn = now_fn

    def generate_reply(
        self,
        user_text: str,
        history: Sequence[Turn],
        *,
        speaker_name: str | None = None,
        speaker_note: str | None = None,
        speaker_facts: Sequence[str] = (),
        deep_mode: bool = False,
        request_started_at: float | None = None,
    ) -> GeminiResponse:
        """Gera resposta no modelo principal e aciona fallback dentro do orçamento."""
        origin = self._clock() if request_started_at is None else request_started_at
        deadline = origin + self._config.total_budget_sec
        primary_timeout = min(self._config.request_timeout_sec, self._remaining_sec(deadline))
        if primary_timeout <= 0.1:
            raise GeminiTimeoutError("Orçamento de tempo esgotado antes da chamada principal.")

        effective_thinking = self._config.thinking_level
        if deep_mode and effective_thinking == "low":
            effective_thinking = "medium"

        try:
            return self._invoke_model(
                model=self._config.model,
                user_text=user_text,
                history=history,
                speaker_name=speaker_name,
                speaker_note=speaker_note,
                speaker_facts=speaker_facts,
                deep_mode=deep_mode,
                timeout_sec=primary_timeout,
                thinking_level=effective_thinking,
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
                speaker_name=speaker_name,
                speaker_note=speaker_note,
                speaker_facts=speaker_facts,
                deep_mode=deep_mode,
                timeout_sec=min(self._config.request_timeout_sec, remaining),
                thinking_level="",
                enable_search=False,
                fallback_used=True,
            )

    def _remaining_sec(self, deadline: float) -> float:
        return deadline - self._clock()

    def _build_system_instruction(
        self,
        speaker_name: str | None,
        speaker_note: str | None = None,
        speaker_facts: Sequence[str] = (),
        deep_mode: bool = False,
    ) -> str:
        now = self._now_fn()
        weekday = _WEEKDAYS_PT[now.weekday()]
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M")
        period = _day_period_pt(now.hour)
        instruction = (
            f"{self._config.system_prompt} "
            f"Agora em Brasília (UTC-3): {weekday}, {date_str}, {time_str} ({period})."
        )
        if deep_mode:
            instruction += (
                " Pedido de aprofundamento: explique com clareza didática e "
                "exemplos curtos em até 6 frases objetivas para leitura em voz alta."
            )
        cleaned_name = sanitize_user_name(speaker_name)
        if cleaned_name:
            instruction += f" Você está conversando com {cleaned_name}."
        if speaker_note and speaker_note.strip():
            instruction += f" Contexto do perfil de quem fala: {speaker_note.strip()}."
        if speaker_facts:
            joined_facts = "; ".join(f.strip() for f in speaker_facts if f.strip())
            if joined_facts:
                instruction += f" Memória permanente sobre quem fala: {joined_facts}."
        return instruction

    def _build_payload(
        self,
        *,
        user_text: str,
        history: Sequence[Turn],
        speaker_name: str | None,
        speaker_note: str | None,
        speaker_facts: Sequence[str],
        deep_mode: bool,
        thinking_level: str,
        enable_search: bool,
    ) -> dict[str, Any]:
        contents = [turn.to_gemini_dict() for turn in history]
        contents.append({"role": "user", "parts": [{"text": user_text}]})

        generation_config: dict[str, Any] = {
            "maxOutputTokens": self._config.max_output_tokens,
            "temperature": self._config.temperature,
        }
        if thinking_level:
            generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}

        sys_text = self._build_system_instruction(
            speaker_name,
            speaker_note,
            speaker_facts=speaker_facts,
            deep_mode=deep_mode,
        )
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": sys_text}]},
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
        speaker_name: str | None,
        speaker_note: str | None,
        speaker_facts: Sequence[str],
        deep_mode: bool,
        timeout_sec: float,
        thinking_level: str,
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
            speaker_name=speaker_name,
            speaker_note=speaker_note,
            speaker_facts=speaker_facts,
            deep_mode=deep_mode,
            thinking_level=thinking_level,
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

        allow_400_fallback = not fallback_used and (bool(thinking_level) or enable_search)
        self._raise_for_status(http_response, allow_400_fallback=allow_400_fallback)
        response = self._parse_response(
            body=http_response.body,
            model=model,
            latency_ms=latency_ms,
            fallback_used=fallback_used,
        )

        log_fn = logger.warning if response.finish_reason == "MAX_TOKENS" else logger.info
        log_fn(
            "Resposta gerada pelo Gemini.",
            extra={
                "model_used": response.model_used,
                "latency_ms": response.latency_ms,
                "fallback_used": response.fallback_used,
                "finish_reason": response.finish_reason,
                "grounded": bool(response.sources),
                "source_count": len(response.sources),
                "prompt_tokens": response.prompt_tokens,
                "output_tokens": response.output_tokens,
                "thoughts_tokens": response.thoughts_tokens,
            },
        )
        return response

    def _raise_for_status(
        self,
        response: HttpResponse,
        *,
        allow_400_fallback: bool = False,
    ) -> None:
        code = response.status_code
        if 200 <= code < 300:
            return

        detail = _extract_error_message(response.body)
        if code in (401, 403):
            raise GeminiAuthError(
                f"Falha de autenticação no Gemini ({code}): {detail}",
                status_code=code,
            )
        if code == 429:
            raise GeminiRateLimitError(
                f"Limite de cota/requisições ({code}): {detail}",
                status_code=code,
            )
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
                retryable=allow_400_fallback,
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
            raise GeminiServiceError(
                "API do Gemini retornou lista de candidatos vazia.",
                retryable=True,
            )

        first = candidates[0]
        if not isinstance(first, dict):
            raise GeminiServiceError("Candidato inválido na resposta do Gemini.", retryable=True)

        raw_reason = first.get("finishReason")
        finish_reason = raw_reason if isinstance(raw_reason, str) else None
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
            raise GeminiServiceError(
                f"Gemini não retornou conteúdo textual útil (finishReason={finish_reason!r}).",
                retryable=True,
            )

        sources = _extract_grounding_sources(first)
        prompt_tokens, output_tokens, thoughts_tokens = _extract_token_counts(data)
        return GeminiResponse(
            text=combined_text,
            model_used=model,
            latency_ms=latency_ms,
            fallback_used=fallback_used,
            sources=sources,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            thoughts_tokens=thoughts_tokens,
            finish_reason=finish_reason,
        )
