"""Personalidade conversacional do Gemini interagindo com a Alexa."""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Sequence

Chooser = Callable[[Sequence[str]], str]

_NAME_CLEAN_RE = re.compile(r"[^A-Za-zÀ-ÿ'-]")

_LAUNCH_WITH_NAME = (
    "Opa, a Alexa me chamou, precisa de algo, {name}?",
    "Cheguei, {name}. A Alexa passou a bola, manda aí.",
    "E aí, {name}, a Alexa me chamou. Qual é a boa?",
    "Na escuta, {name}. A Alexa pediu reforço, pode perguntar.",
)
_LAUNCH_GENERIC = (
    "Opa, a Alexa me chamou, precisa de algo?",
    "Cheguei. A Alexa passou a bola, manda aí.",
    "E aí, a Alexa me chamou. Qual é a boa?",
    "Na escuta. A Alexa pediu reforço, pode perguntar.",
)

_HANDOFF_WITH_NAME = (
    "Fechado, {name}, vou devolver pra Alexa. Até mais.",
    "Beleza, {name}, passando a bola de volta pra Alexa.",
    "Tô saindo de cena, {name}. A Alexa assume daqui.",
)
_HANDOFF_GENERIC = (
    "Fechado, vou devolver pra Alexa. Até mais.",
    "Beleza, passando a bola de volta pra Alexa.",
    "Tô saindo de cena. A Alexa assume daqui.",
)

_STOP_WITH_NAME = (
    "Beleza, {name}, devolvendo pra Alexa. Até a próxima.",
    "Valeu, {name}, qualquer coisa manda a Alexa me chamar.",
)
_STOP_GENERIC = (
    "Beleza, devolvendo pra Alexa. Até a próxima.",
    "Valeu, qualquer coisa manda a Alexa me chamar.",
)

_CLEAR_WITH_NAME = (
    "Pronto, {name}, memória zerada. Pode mandar assunto novo.",
    "Feito, {name}, esqueci a conversa anterior. O que você quer saber agora?",
)
_CLEAR_GENERIC = (
    "Pronto, memória zerada. Pode mandar assunto novo.",
    "Feito, esqueci a conversa anterior. O que você quer saber agora?",
)

_REPROMPTS = (
    "Mais alguma coisa?",
    "Quer puxar outro assunto?",
    "Pode mandar outra pergunta.",
)


def sanitize_user_name(name: str | None) -> str | None:
    """Extrai e limpa o primeiro nome do usuário para uso seguro em voz."""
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


def build_launch_greeting(
    user_name: str | None = None,
    chooser: Chooser = random.choice,
) -> tuple[str, str]:
    """Retorna (saudação inicial, reprompt) personalizada ao entrar na skill."""
    name = sanitize_user_name(user_name)
    if name:
        greeting = chooser(_LAUNCH_WITH_NAME).format(name=name)
        reprompt = f"Tô ouvindo, {name}. Pode mandar sua pergunta."
        return greeting, reprompt
    return chooser(_LAUNCH_GENERIC), "Tô ouvindo. Pode mandar sua pergunta."


def build_handoff_to_alexa(
    user_name: str | None = None,
    chooser: Chooser = random.choice,
) -> str:
    """Despedida quando o usuário pede para devolver a vez para a Alexa."""
    name = sanitize_user_name(user_name)
    if name:
        return chooser(_HANDOFF_WITH_NAME).format(name=name)
    return chooser(_HANDOFF_GENERIC)


def build_stop_goodbye(
    user_name: str | None = None,
    chooser: Chooser = random.choice,
) -> str:
    """Despedida curta para comandos padrão de parada ou cancelamento."""
    name = sanitize_user_name(user_name)
    if name:
        return chooser(_STOP_WITH_NAME).format(name=name)
    return chooser(_STOP_GENERIC)


def build_clear_history_reply(
    user_name: str | None = None,
    chooser: Chooser = random.choice,
) -> tuple[str, str]:
    """Resposta ao limpar o contexto mantendo o microfone aberto."""
    name = sanitize_user_name(user_name)
    text = chooser(_CLEAR_WITH_NAME).format(name=name) if name else chooser(_CLEAR_GENERIC)
    return text, "Pode mandar sua nova pergunta."


def build_repeat_empty_reply(user_name: str | None = None) -> str:
    """Resposta caso peçam repetição antes da primeira pergunta."""
    name = sanitize_user_name(user_name)
    if name:
        return f"Ainda nem comecei a falar, {name}. Manda a primeira pergunta."
    return "Ainda nem comecei a falar. Manda a primeira pergunta."


def build_help_reply() -> str:
    """Explica os comandos principais em tom conversacional."""
    return (
        "Pode perguntar qualquer coisa começando com como, o que, por que, quem ou me diz. "
        "Para devolver pra Alexa, diga chama ela, chame a Alexa ou parar."
    )


def build_fallback_reply() -> str:
    """Orienta quando o modelo de voz da Alexa não casa com nenhum intent."""
    return "A Alexa me passou meio cortado e não captei direito. Tenta começar com como, o que ou me diz."


def build_empty_slot_reply() -> str:
    """Pede repetição quando o slot de pergunta vem vazio."""
    return "Não peguei sua pergunta direito. Pode repetir?"


def build_timeout_reply() -> str:
    """Resposta quando a API estoura o orçamento de tempo."""
    return "Demorei demais pensando e a Alexa já tá me apressando. Tenta perguntar de um jeito mais curto?"


def build_rate_limit_reply() -> str:
    """Resposta quando há limite temporário de requisições (429)."""
    return "Tô com fila no servidor agora. Me chama de novo em alguns segundos."


def build_auth_error_reply() -> str:
    """Resposta amigável para falha de chave ou permissão na API."""
    return "A chave da API do Gemini foi recusada ou está sem permissão. Vale conferir no Google AI Studio."


def build_blocked_error_reply() -> str:
    """Resposta quando o filtro de segurança bloqueia o retorno."""
    return "Não posso responder a esse pedido por causa das regras de segurança."


def build_service_error_reply() -> str:
    """Resposta para indisponibilidade transitória do serviço Gemini."""
    return "Deu uma travada do meu lado aqui. Tenta de novo em instantes."


def build_unexpected_error_reply() -> str:
    """Resposta segura para erro interno inesperado."""
    return "Tive um imprevisto pra responder agora. Tenta novamente."


def build_reprompt(chooser: Chooser = random.choice) -> str:
    """Gera pergunta curta para manter a conversa aberta."""
    return chooser(_REPROMPTS)
