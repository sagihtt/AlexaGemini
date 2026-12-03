"""Personalidade conversacional do Gemini interagindo com a Alexa."""

from __future__ import annotations

import random
import re
from typing import Callable, Sequence

from src.models import PersonalizedMessage

Chooser = Callable[[Sequence[PersonalizedMessage]], PersonalizedMessage]
StrChooser = Callable[[Sequence[str]], str]

_NAME_CLEAN_RE = re.compile(r"[^A-Za-zÀ-ÿ'-]")
_PERSON_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{4,128}$")

_LAUNCH_MESSAGES = (
    PersonalizedMessage(
        "A Alexa me chamou, precisa de algo, {name}?",
        "A Alexa me chamou, precisa de algo?",
    ),
    PersonalizedMessage(
        (
            "Cheguei, {name}. Mesma voz da Alexa, mas agora quem tá falando "
            "é a irmã gêmea dela. Manda aí."
        ),
        (
            "Cheguei. Mesma voz da Alexa, mas agora quem tá falando "
            "é a irmã gêmea dela. Manda aí."
        ),
    ),
    PersonalizedMessage(
        (
            "E aí, {name}! Não estranha a voz igual à da Alexa não, "
            "sou a irmã gêmea dela. Qual é a boa?"
        ),
        (
            "E aí! Não estranha a voz igual à da Alexa não, "
            "sou a irmã gêmea dela. Qual é a boa?"
        ),
    ),
    PersonalizedMessage(
        "Na escuta, {name}. A Alexa passou a bola pra irmã gêmea dela, pode perguntar.",
        "Na escuta. A Alexa passou a bola pra irmã gêmea dela, pode perguntar.",
    ),
)

_LAUNCH_REPROMPT = PersonalizedMessage(
    "Tô ouvindo, {name}. Pode mandar sua pergunta.",
    "Tô ouvindo. Pode mandar sua pergunta.",
)

_HANDOFF_MESSAGES = (
    PersonalizedMessage(
        "Fechado, {name}, vou devolver pra minha gêmea, a Alexa. Até mais.",
        "Fechado, vou devolver pra minha gêmea, a Alexa. Até mais.",
    ),
    PersonalizedMessage(
        "Beleza, {name}, passando a bola de volta pra Alexa.",
        "Beleza, passando a bola de volta pra Alexa.",
    ),
    PersonalizedMessage(
        "Tô saindo de cena, {name}. Minha irmã gêmea assume daqui.",
        "Tô saindo de cena. Minha irmã gêmea assume daqui.",
    ),
)

_STOP_MESSAGES = (
    PersonalizedMessage(
        "Beleza, {name}, devolvendo pra Alexa. Até a próxima.",
        "Beleza, devolvendo pra Alexa. Até a próxima.",
    ),
    PersonalizedMessage(
        "Valeu, {name}, qualquer coisa manda minha gêmea me chamar.",
        "Valeu, qualquer coisa manda minha gêmea me chamar.",
    ),
)

_CLEAR_MESSAGES = (
    PersonalizedMessage(
        "Pronto, {name}, memória zerada. Pode mandar assunto novo.",
        "Pronto, memória zerada. Pode mandar assunto novo.",
    ),
    PersonalizedMessage(
        "Feito, {name}, esqueci a conversa anterior. O que você quer saber agora?",
        "Feito, esqueci a conversa anterior. O que você quer saber agora?",
    ),
)

_CLEAR_REPROMPT = PersonalizedMessage(
    "Pode mandar sua nova pergunta, {name}.",
    "Pode mandar sua nova pergunta.",
)

_REPEAT_EMPTY_MESSAGE = PersonalizedMessage(
    "Ainda nem comecei a falar, {name}. Manda a primeira pergunta.",
    "Ainda nem comecei a falar. Manda a primeira pergunta.",
)

_EMPTY_SLOT_MESSAGE = PersonalizedMessage(
    "Não peguei sua pergunta direito, {name}. Pode repetir?",
    "Não peguei sua pergunta direito. Pode repetir?",
)

_TIMEOUT_MESSAGE = PersonalizedMessage(
    (
        "Demorei demais pensando, {name}, e a Alexa já tá me apressando. "
        "Tenta perguntar de um jeito mais curto?"
    ),
    (
        "Demorei demais pensando e a Alexa já tá me apressando. "
        "Tenta perguntar de um jeito mais curto?"
    ),
)

_REPROMPTS = (
    "Mais alguma coisa?",
    "Quer puxar outro assunto?",
    "Pode mandar outra pergunta.",
)


def sanitize_user_name(name: str | None) -> str | None:
    """Extrai e limpa o primeiro nome do usuário para uso seguro em voz e cartões."""
    if not isinstance(name, str):
        return None
    parts = name.strip().split()
    if not parts:
        return None
    cleaned = _NAME_CLEAN_RE.sub("", parts[0])[:30]
    if not cleaned or not any(ch.isalpha() for ch in cleaned):
        return None
    if cleaned.islower():
        return cleaned[0].upper() + cleaned[1:]
    return cleaned


def sanitize_person_id(person_id: str | None) -> str | None:
    """Valida o identificador personId da Alexa evitando caracteres inseguros."""
    if not isinstance(person_id, str):
        return None
    cleaned = person_id.strip()
    if not _PERSON_ID_RE.match(cleaned):
        return None
    return cleaned


def build_launch_greeting(
    chooser: Chooser = random.choice,
) -> tuple[PersonalizedMessage, PersonalizedMessage]:
    """Retorna (saudação inicial, reprompt) ao entrar na conversa com o Gemini."""
    return chooser(_LAUNCH_MESSAGES), _LAUNCH_REPROMPT


def build_handoff_to_alexa(chooser: Chooser = random.choice) -> PersonalizedMessage:
    """Despedida quando o usuário pede para devolver a vez para a Alexa."""
    return chooser(_HANDOFF_MESSAGES)


def build_stop_goodbye(chooser: Chooser = random.choice) -> PersonalizedMessage:
    """Despedida curta para comandos padrão de parada ou cancelamento."""
    return chooser(_STOP_MESSAGES)


def build_clear_history_reply(
    chooser: Chooser = random.choice,
) -> tuple[PersonalizedMessage, PersonalizedMessage]:
    """Resposta ao limpar o contexto mantendo o microfone aberto."""
    return chooser(_CLEAR_MESSAGES), _CLEAR_REPROMPT


def build_repeat_empty_reply() -> PersonalizedMessage:
    """Resposta caso peçam repetição antes da primeira pergunta."""
    return _REPEAT_EMPTY_MESSAGE


def build_empty_slot_reply() -> PersonalizedMessage:
    """Pede repetição quando o slot de pergunta vem vazio."""
    return _EMPTY_SLOT_MESSAGE


def build_timeout_reply() -> PersonalizedMessage:
    """Resposta quando a API estoura o orçamento de tempo."""
    return _TIMEOUT_MESSAGE


def build_help_reply() -> str:
    """Explica os comandos principais em tom conversacional."""
    return (
        "Pode perguntar qualquer coisa começando com como, o que, por que, quem, "
        "explica, pesquisa ou me diz. "
        "Para devolver pra Alexa, diga chama ela, chame a Alexa ou parar."
    )


def build_fallback_reply() -> str:
    """Orienta quando o modelo de voz da Alexa não casa com nenhum intent."""
    return (
        "A Alexa me passou meio cortado e não captei direito. "
        "Tenta começar com como, o que ou me diz."
    )


def build_rate_limit_reply() -> str:
    """Resposta quando há limite temporário de requisições (429)."""
    return "Tô com fila no servidor agora. Me chama de novo em alguns segundos."


def build_auth_error_reply() -> str:
    """Resposta amigável para falha de chave ou permissão na API."""
    return (
        "A chave da API do Gemini foi recusada ou está sem permissão. "
        "Vale conferir no Google AI Studio."
    )


def build_blocked_error_reply() -> str:
    """Resposta quando o filtro de segurança bloqueia o retorno."""
    return "Não posso responder a esse pedido por causa das regras de segurança."


def build_service_error_reply() -> str:
    """Resposta para indisponibilidade transitória do serviço Gemini."""
    return "Deu uma travada do meu lado aqui. Tenta de novo em instantes."


def build_unexpected_error_reply() -> str:
    """Resposta segura para erro interno inesperado."""
    return "Tive um imprevisto pra responder agora. Tenta novamente."


def build_reprompt(chooser: StrChooser = random.choice) -> str:
    """Gera pergunta curta para manter a conversa aberta."""
    return chooser(_REPROMPTS)


def build_fact_saved_reply(fact: str) -> PersonalizedMessage:
    """Confirma que um fato permanente foi salvo na memória do falante."""
    return PersonalizedMessage(
        f"Guardado na memória, {{name}}: {fact}.",
        f"Guardado na memória: {fact}.",
    )


def build_facts_empty_reply() -> PersonalizedMessage:
    """Informa quando ainda não há fatos permanentes gravados para quem fala."""
    return PersonalizedMessage(
        (
            "Ainda não anotei nada permanente sobre você, {name}. "
            "Pode dizer lembra que seguido do que quiser guardar."
        ),
        (
            "Ainda não anotei nada permanente sobre você. "
            "Pode dizer lembra que seguido do que quiser guardar."
        ),
    )


def build_facts_cleared_reply() -> PersonalizedMessage:
    """Confirma exclusão dos fatos permanentes salvos."""
    return PersonalizedMessage(
        "Pronto, {name}, apaguei suas notas permanentes da memória.",
        "Pronto, apaguei suas notas permanentes da memória.",
    )
