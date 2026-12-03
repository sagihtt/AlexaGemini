"""Caso de uso central que orquestra perguntas, memória e respostas da Alexa."""

from __future__ import annotations

import logging
import random
from typing import Any, Callable, Sequence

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
from src.intent_parser import (
    build_user_prompt,
    extract_memory_command,
    is_deep_query,
    is_natural_farewell,
)
from src.memory_store import UserMemoryStore
from src.models import PersonalizedMessage, SkillReply, SpeakerIdentity
from src.persona import (
    build_auth_error_reply,
    build_blocked_error_reply,
    build_clear_history_reply,
    build_empty_slot_reply,
    build_fact_saved_reply,
    build_facts_cleared_reply,
    build_facts_empty_reply,
    build_fallback_reply,
    build_handoff_to_alexa,
    build_help_reply,
    build_launch_greeting,
    build_rate_limit_reply,
    build_repeat_empty_reply,
    build_reprompt,
    build_service_error_reply,
    build_stop_goodbye,
    build_timeout_reply,
    build_unexpected_error_reply,
)
from src.speech_formatter import (
    SFX_CLEAR,
    SFX_EXIT,
    SFX_LAUNCH,
    attach_sound_effect,
    build_audio_tag,
    format_for_alexa_speech,
    format_for_card,
    format_plain_for_speech,
    render_personalized_card,
    render_personalized_ssml,
    strip_markdown,
    truncate_smart,
)

logger = logging.getLogger("alexa_gemini.service")

DEFAULT_CARD_TITLE = "Assistente Gemini"
Selector = Callable[[Sequence[Any]], Any]


class AssistantService:
    """Regras de aplicação independentes do SDK específico da Alexa."""

    def __init__(
        self,
        config: AppConfig,
        gemini_client: GeminiClient,
        conversation: ConversationManager,
        chooser: Selector = random.choice,
        tts_synthesizer: Any = None,
        memory_store: UserMemoryStore | None = None,
    ) -> None:
        self._config = config
        self._gemini = gemini_client
        self._conversation = conversation
        self._chooser = chooser
        self._tts = tts_synthesizer
        self._memory = memory_store

    def _maybe_synthesize_speech(
        self,
        plain_text: str,
        fallback_ssml: str,
        *,
        request_started_at: float | None = None,
        cacheable: bool = False,
    ) -> str:
        if self._tts is None or not self._config.google_tts_enabled:
            return fallback_ssml
        audio_url = self._tts.synthesize_to_url(
            plain_text,
            request_started_at=request_started_at,
            cacheable=cacheable,
        )
        if audio_url:
            return build_audio_tag(audio_url)
        return fallback_ssml

    def _voice_reply(
        self,
        plain_text: str,
        *,
        reprompt: str | None = None,
        card_content: str | None = None,
        should_end_session: bool = False,
    ) -> SkillReply:
        voice = self._config.voice_name
        expressive = self._config.enable_expressive_ssml
        voice_pitch = self._config.voice_pitch
        fallback_speech = format_plain_for_speech(
            plain_text,
            voice_name=voice,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )
        speech = self._maybe_synthesize_speech(
            plain_text,
            fallback_speech,
            cacheable=True,
        )
        rendered_reprompt: str | None = None
        if reprompt:
            fallback_reprompt = format_plain_for_speech(
                reprompt,
                voice_name=voice,
                expressive=expressive,
                voice_pitch=voice_pitch,
            )
            rendered_reprompt = self._maybe_synthesize_speech(
                reprompt,
                fallback_reprompt,
                cacheable=True,
            )
        return SkillReply(
            speech=speech,
            reprompt=rendered_reprompt,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_content if card_content is not None else plain_text,
            should_end_session=should_end_session,
        )

    def _personalized_reply(
        self,
        message: PersonalizedMessage,
        speaker: SpeakerIdentity | None,
        *,
        reprompt_message: PersonalizedMessage | None = None,
        reprompt_plain: str | None = None,
        should_end_session: bool = False,
        prefix_sound: str = "",
        suffix_sound: str = "",
    ) -> SkillReply:
        voice = self._config.voice_name
        expressive = self._config.enable_expressive_ssml
        voice_pitch = self._config.voice_pitch
        card_text = render_personalized_card(message, speaker)
        fallback_speech = render_personalized_ssml(
            message,
            speaker,
            voice_name=voice,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )
        speech = self._maybe_synthesize_speech(
            card_text,
            fallback_speech,
            cacheable=True,
        )
        if self._config.enable_sound_effects and (prefix_sound or suffix_sound):
            speech = attach_sound_effect(
                speech,
                prefix_sound=prefix_sound,
                suffix_sound=suffix_sound,
            )
        if reprompt_message is not None:
            reprompt_plain_text = render_personalized_card(reprompt_message, speaker)
            fallback_reprompt = render_personalized_ssml(
                reprompt_message,
                speaker,
                voice_name=voice,
                expressive=expressive,
                voice_pitch=voice_pitch,
            )
            reprompt = self._maybe_synthesize_speech(
                reprompt_plain_text,
                fallback_reprompt,
                cacheable=True,
            )
        elif reprompt_plain is not None:
            fallback_reprompt = format_plain_for_speech(
                reprompt_plain,
                voice_name=voice,
                expressive=expressive,
                voice_pitch=voice_pitch,
            )
            reprompt = self._maybe_synthesize_speech(
                reprompt_plain,
                fallback_reprompt,
                cacheable=True,
            )
        else:
            reprompt = None

        return SkillReply(
            speech=speech,
            reprompt=reprompt,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_text,
            should_end_session=should_end_session,
        )

    def handle_launch(self, speaker: SpeakerIdentity | None = None) -> SkillReply:
        """Saudação inicial personalizada ao entrar na conversa com o Gemini."""
        if self._memory is not None:
            self._memory.load(speaker)
        greeting, reprompt = build_launch_greeting(chooser=self._chooser)
        return self._personalized_reply(
            greeting,
            speaker,
            reprompt_message=reprompt,
            prefix_sound=SFX_LAUNCH,
        )

    def handle_remember_fact(
        self,
        raw_fact: str | None,
        speaker: SpeakerIdentity | None = None,
        *,
        one_shot: bool = False,
    ) -> SkillReply:
        """Salva um fato permanente para quem está falando sem gastar chamada ao Gemini."""
        cleaned = " ".join((raw_fact or "").split()).strip(" .;")
        if not cleaned:
            return self._personalized_reply(
                build_empty_slot_reply(),
                speaker,
                reprompt_plain="O que você quer que eu guarde na memória?",
            )

        saved = (
            self._memory.add_fact(speaker, cleaned)
            if self._memory is not None
            else cleaned[:200]
        ) or cleaned[:200]
        reprompt_plain = None if one_shot else build_reprompt(chooser=self._chooser)
        return self._personalized_reply(
            build_fact_saved_reply(saved),
            speaker,
            reprompt_plain=reprompt_plain,
            should_end_session=one_shot,
        )

    def handle_list_facts(
        self,
        speaker: SpeakerIdentity | None = None,
        *,
        one_shot: bool = False,
    ) -> SkillReply:
        """Lê em voz alta os fatos permanentes registrados para quem fala."""
        facts = self._memory.get_facts(speaker) if self._memory is not None else []
        reprompt_plain = None if one_shot else build_reprompt(chooser=self._chooser)
        if not facts:
            return self._personalized_reply(
                build_facts_empty_reply(),
                speaker,
                reprompt_plain=reprompt_plain,
                should_end_session=one_shot,
            )

        summary = f"Sobre você eu lembro que: {'; '.join(facts)}."
        return self._voice_reply(
            summary,
            reprompt=reprompt_plain,
            should_end_session=one_shot,
        )

    def handle_clear_facts(
        self,
        speaker: SpeakerIdentity | None = None,
        *,
        one_shot: bool = False,
    ) -> SkillReply:
        """Apaga todas as notas permanentes salvas para o falante atual."""
        if self._memory is not None:
            self._memory.clear_facts(speaker)
        reprompt_plain = None if one_shot else build_reprompt(chooser=self._chooser)
        return self._personalized_reply(
            build_facts_cleared_reply(),
            speaker,
            reprompt_plain=reprompt_plain,
            should_end_session=one_shot,
            prefix_sound=SFX_CLEAR,
        )

    def handle_query(
        self,
        intent_name: str,
        raw_slot_value: str | None,
        session_attributes: dict[str, Any],
        speaker: SpeakerIdentity | None = None,
        *,
        request_started_at: float | None = None,
        one_shot: bool = False,
    ) -> SkillReply:
        """Processa uma pergunta de voz, mantém contexto e formata voz + cartão."""
        if not one_shot and is_natural_farewell(raw_slot_value):
            return self.handle_handoff_to_alexa(speaker=speaker)

        prompt = build_user_prompt(intent_name, raw_slot_value)
        if not prompt:
            return self._personalized_reply(
                build_empty_slot_reply(),
                speaker,
                reprompt_plain="Pode repetir o que gostaria de saber?",
            )

        if not one_shot and is_natural_farewell(prompt):
            return self.handle_handoff_to_alexa(speaker=speaker)

        mem_cmd = extract_memory_command(prompt)
        if mem_cmd is not None:
            action, payload = mem_cmd
            if action == "save_fact":
                return self.handle_remember_fact(payload, speaker=speaker, one_shot=one_shot)
            if action == "list_facts":
                return self.handle_list_facts(speaker=speaker, one_shot=one_shot)
            if action == "clear_facts":
                return self.handle_clear_facts(speaker=speaker, one_shot=one_shot)

        history = self._conversation.get_history(session_attributes)
        if not history and self._memory is not None:
            recent = self._memory.get_valid_recent_turns(speaker)
            if recent:
                history = recent
                session_attributes["history"] = [t.to_session_dict() for t in recent]

        reprompt_plain = build_reprompt(chooser=self._chooser)
        speaker_name = speaker.display_name if speaker else None
        speaker_note = speaker.profile_note if speaker else None
        speaker_facts = self._memory.get_facts(speaker) if self._memory is not None else []
        deep_mode = self._config.enable_adaptive_depth and is_deep_query(prompt)

        call_kwargs: dict[str, Any] = {
            "speaker_name": speaker_name,
            "request_started_at": request_started_at,
        }
        if speaker_note is not None:
            call_kwargs["speaker_note"] = speaker_note
        if speaker_facts:
            call_kwargs["speaker_facts"] = speaker_facts
        if deep_mode:
            call_kwargs["deep_mode"] = True

        try:
            result = self._gemini.generate_reply(prompt, history, **call_kwargs)
        except GeminiAuthError as exc:
            logger.error("Erro de autenticação na API do Gemini: %s", exc)
            return self._voice_reply(build_auth_error_reply(), reprompt=reprompt_plain)
        except GeminiRateLimitError as exc:
            logger.warning("Limite de requisições atingido no Gemini: %s", exc)
            return self._voice_reply(build_rate_limit_reply(), reprompt=reprompt_plain)
        except GeminiTimeoutError as exc:
            logger.warning("Timeout aguardando resposta do Gemini: %s", exc)
            return self._personalized_reply(
                build_timeout_reply(),
                speaker,
                reprompt_plain=reprompt_plain,
            )
        except GeminiBlockedError as exc:
            logger.info("Resposta bloqueada por segurança: %s", exc)
            return self._voice_reply(build_blocked_error_reply(), reprompt=reprompt_plain)
        except GeminiServiceError as exc:
            logger.error("Erro do serviço Gemini: %s", exc)
            return self._voice_reply(build_service_error_reply(), reprompt=reprompt_plain)
        except Exception:
            logger.exception("Erro inesperado ao consultar o Gemini.")
            return self._voice_reply(build_unexpected_error_reply(), reprompt=reprompt_plain)

        voice = self._config.voice_name
        expressive = self._config.enable_expressive_ssml
        voice_pitch = self._config.voice_pitch
        speech_max_chars = (
            self._config.deep_max_speech_chars if deep_mode else self._config.max_speech_chars
        )
        fallback_speech = format_for_alexa_speech(
            result.text,
            max_chars=speech_max_chars,
            voice_name=voice,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )
        plain_for_tts = truncate_smart(
            strip_markdown(result.text),
            max_chars=speech_max_chars,
        ) or "Não encontrei uma resposta para isso."
        speech = self._maybe_synthesize_speech(
            plain_for_tts,
            fallback_speech,
            request_started_at=request_started_at,
            cacheable=False,
        )
        card_content = format_for_card(result.text, sources=result.sources)
        updated_turns = self._conversation.record_exchange_and_reply(
            session_attributes,
            prompt,
            result.text,
            speech,
            card_content,
        )
        if self._memory is not None:
            self._memory.save_recent_turns(speaker, updated_turns)

        if one_shot:
            return SkillReply(
                speech=speech,
                reprompt=None,
                card_title=DEFAULT_CARD_TITLE,
                card_content=card_content,
                should_end_session=True,
            )

        fallback_reprompt = format_plain_for_speech(
            reprompt_plain,
            voice_name=voice,
            expressive=expressive,
            voice_pitch=voice_pitch,
        )
        reprompt = self._maybe_synthesize_speech(
            reprompt_plain,
            fallback_reprompt,
            request_started_at=request_started_at,
            cacheable=True,
        )

        return SkillReply(
            speech=speech,
            reprompt=reprompt,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_content,
        )

    def handle_clear_history(
        self,
        session_attributes: dict[str, Any],
        speaker: SpeakerIdentity | None = None,
    ) -> SkillReply:
        """Apaga o histórico da sessão mantendo o canal aberto e preservando a conta."""
        self._conversation.clear(session_attributes)
        if self._memory is not None:
            self._memory.clear_recent_turns(speaker)
        message, reprompt = build_clear_history_reply(chooser=self._chooser)
        return self._personalized_reply(
            message,
            speaker,
            reprompt_message=reprompt,
            prefix_sound=SFX_CLEAR,
        )

    def handle_repeat(
        self,
        session_attributes: dict[str, Any],
        speaker: SpeakerIdentity | None = None,
    ) -> SkillReply:
        """Repete a última resposta salva na sessão atual."""
        last_reply = self._conversation.get_last_reply(session_attributes)
        if not last_reply:
            return self._personalized_reply(
                build_repeat_empty_reply(),
                speaker,
                reprompt_plain="Qual é a sua pergunta?",
            )

        speech, card_content = last_reply
        reprompt_plain = build_reprompt(chooser=self._chooser)
        fallback_reprompt = format_plain_for_speech(
            reprompt_plain,
            voice_name=self._config.voice_name,
            expressive=self._config.enable_expressive_ssml,
            voice_pitch=self._config.voice_pitch,
        )
        reprompt = self._maybe_synthesize_speech(
            reprompt_plain,
            fallback_reprompt,
            cacheable=True,
        )
        return SkillReply(
            speech=speech,
            reprompt=reprompt,
            card_title=DEFAULT_CARD_TITLE,
            card_content=card_content,
        )

    def handle_help(self) -> SkillReply:
        """Explica exemplos de comandos aceitos pelo modelo de voz."""
        return self._voice_reply(
            build_help_reply(),
            reprompt="O que você gostaria de perguntar?",
        )

    def handle_fallback(self) -> SkillReply:
        """Orienta o usuário quando a frase não encaixar em nenhum intent."""
        return self._voice_reply(
            build_fallback_reply(),
            reprompt="Pode tentar perguntar de outro jeito?",
        )

    def handle_handoff_to_alexa(self, speaker: SpeakerIdentity | None = None) -> SkillReply:
        """Encerra a sessão devolvendo o controle para a Alexa."""
        return self._personalized_reply(
            build_handoff_to_alexa(chooser=self._chooser),
            speaker,
            should_end_session=True,
            suffix_sound=SFX_EXIT,
        )

    def handle_stop(self, speaker: SpeakerIdentity | None = None) -> SkillReply:
        """Encerra a sessão atual em comandos de parada ou cancelamento."""
        return self._personalized_reply(
            build_stop_goodbye(chooser=self._chooser),
            speaker,
            should_end_session=True,
            suffix_sound=SFX_EXIT,
        )
