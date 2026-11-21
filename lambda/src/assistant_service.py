"""Caso de uso central que orquestra perguntas, memória e respostas da Alexa."""

from __future__ import annotations

import logging
from typing import Any

from src.config import AppConfig
from src.conversation import ConversationManager
from src.exceptions import (
    GeminiAuthError,
    GeminiBlockedError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from src.gemini_client import GeminiClient
from src.intent_parser import build_user_prompt
from src.models import SkillReply
from src.speech_formatter import format_for_alexa_speech, format_for_card

logger = logging.getLogger("alexa_gemini.service")

DEFAULT_CARD_TITLE = "Assistente Gemini"
DEFAULT_REPROMPT = "Quer perguntar mais alguma coisa?"


class AssistantService:
    """Regras de aplicação independentes do SDK específico da Alexa."""

    def __init__(
        self,
        config: AppConfig,
        gemini_client: GeminiClient,
        conversation: ConversationManager,
    ) -> None:
        self._config = config
        self._gemini = gemini_client
        self._conversation = conversation

    def handle_launch(self) -> SkillReply:
        """Mensagem inicial quando o usuário abre a skill sem pergunta direta."""
        speech = "Gemini pronto. Pode fazer sua pergunta."
        return SkillReply(
            speech=speech,
            reprompt="Qual é a sua pergunta?",
            card_title=DEFAULT_CARD_TITLE,
            card_content=speech,
        )

    def handle_query(
        self,
        intent_name: str,
        raw_slot_value: str | None,
        session_attributes: dict[str, Any],
    ) -> SkillReply:
        """Processa uma pergunta de voz, mantém contexto e formata voz + cartão."""
        prompt = build_user_prompt(intent_name, raw_slot_value)
        if not prompt:
            speech = "Não entendi a sua pergunta. Pode repetir?"
            return SkillReply(
                speech=speech,
                reprompt="Pode repetir o que gostaria de saber?",
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )

        history = self._conversation.get_history(session_attributes)

        try:
            result = self._gemini.generate_reply(prompt, history)
        except GeminiAuthError as exc:
            logger.error("Erro de autenticação na API do Gemini: %s", exc)
            speech = (
                "A chave da API do Gemini foi recusada ou não tem permissão. "
                "Confira a configuração da conta no Google AI Studio."
            )
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )
        except GeminiRateLimitError as exc:
            logger.warning("Limite de requisições atingido no Gemini: %s", exc)
            speech = (
                "O Gemini atingiu o limite temporário de requisições. "
                "Tente novamente em alguns segundos."
            )
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )
        except GeminiTimeoutError as exc:
            logger.warning("Timeout aguardando resposta do Gemini: %s", exc)
            speech = (
                "O Gemini demorou mais que o esperado para responder. "
                "Pode fazer uma pergunta mais direta?"
            )
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )
        except GeminiBlockedError as exc:
            logger.info("Resposta bloqueada por segurança: %s", exc)
            speech = "Não consegui responder a esse pedido por causa das políticas de segurança."
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )
        except GeminiServiceError as exc:
            logger.error("Erro do serviço Gemini: %s", exc)
            speech = "Não consegui falar com o Gemini agora. Tente novamente em instantes."
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )
        except Exception:
            logger.exception("Erro inesperado ao consultar o Gemini.")
            speech = "Tive um problema inesperado para responder agora. Tente novamente."
            return SkillReply(
                speech=speech,
                reprompt=DEFAULT_REPROMPT,
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )

        self._conversation.append_exchange(session_attributes, prompt, result.text)
        speech = format_for_alexa_speech(result.text, max_chars=self._config.max_speech_chars)
        card_content = format_for_card(result.text, sources=result.sources)
        self._conversation.save_last_reply(session_attributes, speech, card_content)

        return SkillReply(
            speech=speech,
            reprompt=DEFAULT_REPROMPT,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_content,
        )

    def handle_clear_history(self, session_attributes: dict[str, Any]) -> SkillReply:
        """Apaga o histórico da sessão mantendo o canal aberto para nova pergunta."""
        self._conversation.clear(session_attributes)
        speech = "Pronto, comecei uma conversa nova. O que você quer saber?"
        return SkillReply(
            speech=speech,
            reprompt="Pode fazer sua nova pergunta.",
            card_title=DEFAULT_CARD_TITLE,
            card_content=speech,
        )

    def handle_repeat(self, session_attributes: dict[str, Any]) -> SkillReply:
        """Repete a última resposta salva na sessão atual."""
        last_reply = self._conversation.get_last_reply(session_attributes)
        if not last_reply:
            speech = "Ainda não respondi nada nesta conversa. Pode fazer uma pergunta."
            return SkillReply(
                speech=speech,
                reprompt="Qual é a sua pergunta?",
                card_title=DEFAULT_CARD_TITLE,
                card_content=speech,
            )

        speech, card_content = last_reply
        return SkillReply(
            speech=speech,
            reprompt=DEFAULT_REPROMPT,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_content,
        )

    def handle_help(self) -> SkillReply:
        """Explica exemplos de comandos aceitos pelo modelo de voz."""
        speech = (
            "Você pode perguntar qualquer coisa começando com como, o que, por que, "
            "quem, traduz ou me diz. Também pode pedir para repetir, limpar conversa ou parar."
        )
        return SkillReply(
            speech=speech,
            reprompt="O que você gostaria de perguntar?",
            card_title=DEFAULT_CARD_TITLE,
            card_content=speech,
        )

    def handle_fallback(self) -> SkillReply:
        """Orienta o usuário quando a frase não encaixar em nenhum intent."""
        speech = "Não captei direito. Tente começar sua frase com me diz, como ou o que."
        return SkillReply(
            speech=speech,
            reprompt="Pode tentar perguntar de outro jeito?",
            card_title=DEFAULT_CARD_TITLE,
            card_content=speech,
        )

    def handle_stop(self) -> SkillReply:
        """Encerra a sessão atual de forma educada."""
        speech = "Até mais."
        return SkillReply(
            speech=speech,
            reprompt=None,
            card_title=DEFAULT_CARD_TITLE,
            card_content=speech,
            should_end_session=True,
        )
