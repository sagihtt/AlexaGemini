"""Simulador local de terminal para testar a skill sem precisar da Echo Dot."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
LAMBDA_DIR = REPO_ROOT / "lambda"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))

from src.assistant_service import AssistantService  # noqa: E402
from src.config import AppConfig  # noqa: E402
from src.conversation import ConversationManager  # noqa: E402
from src.gemini_client import GeminiClient, HttpResponse  # noqa: E402
from src.models import SkillReply, SpeakerIdentity  # noqa: E402
from src.observability import configure_logging  # noqa: E402
from src.persona import sanitize_person_id, sanitize_user_name  # noqa: E402

_PHRASE_PREFIX_MAP: tuple[tuple[str, str], ...] = (
    ("o que ", "OQueIntent"),
    ("por que ", "PorQueIntent"),
    ("como ", "ComoIntent"),
    ("quem ", "QuemIntent"),
    ("quais ", "QuaisIntent"),
    ("qual ", "QualIntent"),
    ("quanto ", "QuantoIntent"),
    ("quando ", "QuandoIntent"),
    ("onde ", "OndeIntent"),
    ("traduza ", "TraduzirIntent"),
    ("traduz ", "TraduzirIntent"),
    ("resuma ", "ResumirIntent"),
    ("resume ", "ResumirIntent"),
    ("me explica ", "ExplicarIntent"),
    ("explique ", "ExplicarIntent"),
    ("explica ", "ExplicarIntent"),
    ("pesquise ", "PesquisarIntent"),
    ("pesquisa ", "PesquisarIntent"),
    ("busca ", "PesquisarIntent"),
    ("me diz ", "PerguntarIntent"),
    ("me fala ", "PerguntarIntent"),
)

_CLEAR_COMMANDS = frozenset(
    {
        "limpar",
        "nova conversa",
        "limpar conversa",
        "esquecer conversa",
        "recomeçar conversa",
        "limpar histórico",
        "começar do zero",
    }
)
_HANDOFF_COMMANDS = frozenset(
    {
        "chame a alexa",
        "chama a alexa",
        "gemini chame a alexa",
        "gemini chama a alexa",
        "gemini, chame a alexa",
        "gemini, chama a alexa",
        "devolve para a alexa",
        "devolva para a alexa",
        "passa para a alexa",
        "volta para a alexa",
        "voltar para a alexa",
        "quero falar com a alexa",
        "chama ela",
        "chame ela",
        "devolve pra ela",
        "passa pra ela",
        "tchau gemini",
        "valeu gemini",
    }
)
_REPEAT_COMMANDS = frozenset({"repetir", "repita", "repete"})
_HELP_COMMANDS = frozenset({"ajuda", "socorro"})
_STOP_COMMANDS = frozenset({"sair", "parar", "cancelar", "tchau"})


class MockTransport:
    """Transporte offline determinístico para validar o fluxo sem gastar cota."""

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_sec: float,
    ) -> HttpResponse:
        contents = payload.get("contents", [])
        last_user = ""
        for item in reversed(contents):
            if item.get("role") == "user":
                last_user = item.get("parts", [{}])[0].get("text", "")
                break

        history_turns = max(0, len(contents) - 1)
        answer = (
            f"Resposta simulada para: {last_user}. "
            f"Este turno considerou {history_turns} mensagens anteriores na sessão."
        )
        body = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": answer}]},
                    "groundingMetadata": {
                        "groundingChunks": [
                            {
                                "web": {
                                    "title": "Documentação Gemini API",
                                    "uri": "https://ai.google.dev/gemini-api/docs",
                                }
                            }
                        ]
                    },
                }
            ],
            "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 24},
        }
        return HttpResponse(status_code=200, body=json.dumps(body, ensure_ascii=False))


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _route_utterance(text: str) -> tuple[str, str | None]:
    lowered = text.strip().lower()
    for prefix, intent_name in _PHRASE_PREFIX_MAP:
        if lowered.startswith(prefix):
            remainder = text.strip()[len(prefix) :].strip()
            return intent_name, remainder or None
    return "PerguntarIntent", text.strip()


def _print_reply(reply: SkillReply) -> None:
    print(f"\n[Alexa SSML Fala ({len(reply.speech)} chars)]: {reply.speech}")
    print(f"[App Card - {reply.card_title}]:\n{reply.card_content}")
    if reply.reprompt and not reply.should_end_session:
        print(f"[Reprompt]: {reply.reprompt}")
    print("-" * 60)


def run_simulator(
    use_mock: bool,
    cli_name: str | None = None,
    cli_person_id: str | None = None,
) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    _load_dotenv(REPO_ROOT / ".env")
    env = dict(os.environ)
    if cli_name is not None:
        env["ALEXA_USER_NAME"] = cli_name
    if use_mock:
        env["GEMINI_API_KEY"] = "AIzaMockKeyForLocalSimulation00000000"
        env.setdefault("LOG_LEVEL", "WARNING")

    config = AppConfig.from_env(env)
    configure_logging(config.log_level)
    transport = MockTransport() if use_mock else None
    client = GeminiClient(config=config, transport=transport)
    conversation = ConversationManager(
        max_turns=config.max_history_turns,
        max_session_bytes=config.max_session_bytes,
    )
    service = AssistantService(config=config, gemini_client=client, conversation=conversation)

    person_id = sanitize_person_id(cli_person_id)
    display_name = sanitize_user_name(config.user_name)
    speaker = SpeakerIdentity(display_name=display_name, person_id=person_id)

    mode_label = "OFFLINE (MOCK)" if use_mock else f"AO VIVO ({config.model})"
    voice_label = config.voice_name or "padrão Alexa"
    identity_label = person_id or display_name or "-"
    print(f"Simulador Assistente Gemini [{mode_label} | voz={voice_label} | id={identity_label}]")
    print("Comandos extras: limpar | repetir | ajuda | chame a alexa | sair")
    print("=" * 60)

    session_attributes: dict[str, Any] = {}
    _print_reply(service.handle_launch(speaker=speaker))

    while True:
        try:
            raw_input = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            _print_reply(service.handle_stop(speaker=speaker))
            break

        if not raw_input:
            continue

        normalized = raw_input.lower()
        if normalized in _HANDOFF_COMMANDS:
            _print_reply(service.handle_handoff_to_alexa(speaker=speaker))
            break
        if normalized in _STOP_COMMANDS:
            _print_reply(service.handle_stop(speaker=speaker))
            break
        if normalized in _CLEAR_COMMANDS:
            _print_reply(service.handle_clear_history(session_attributes, speaker=speaker))
            continue
        if normalized in _REPEAT_COMMANDS:
            _print_reply(service.handle_repeat(session_attributes, speaker=speaker))
            continue
        if normalized in _HELP_COMMANDS:
            _print_reply(service.handle_help())
            continue

        intent_name, slot_value = _route_utterance(raw_input)
        reply = service.handle_query(intent_name, slot_value, session_attributes, speaker=speaker)
        _print_reply(reply)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Simulador local da skill Alexa + Gemini.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Executa sem chamar a API real do Gemini (não exige chave paga).",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="Define o primeiro nome do usuário para simular saudação personalizada.",
    )
    parser.add_argument(
        "--person-id",
        default=None,
        help="Simula um personId do Alexa Voice ID para testar <alexa:name>.",
    )
    args = parser.parse_args()
    return run_simulator(use_mock=args.mock, cli_name=args.name, cli_person_id=args.person_id)


if __name__ == "__main__":
    raise SystemExit(main())
