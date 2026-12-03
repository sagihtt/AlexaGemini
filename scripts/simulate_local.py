"""Simulador local de terminal para testar a skill sem precisar da Echo Dot."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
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
from src.memory_store import UserMemoryStore  # noqa: E402
from src.models import SkillReply, SpeakerIdentity  # noqa: E402
from src.observability import configure_logging  # noqa: E402
from src.persona import sanitize_person_id, sanitize_user_name  # noqa: E402

_PHRASE_PREFIX_MAP: tuple[tuple[str, str], ...] = (
    ("o que ", "OQueIntent"),
    ("por que ", "PorQueIntent"),
    ("porque ", "PorQueIntent"),
    ("como ", "ComoIntent"),
    ("quem ", "QuemIntent"),
    ("quais ", "QuaisIntent"),
    ("qual ", "QualIntent"),
    ("quanto ", "QuantoIntent"),
    ("quando ", "QuandoIntent"),
    ("onde ", "OndeIntent"),
    ("me traduza ", "TraduzirIntent"),
    ("me traduz ", "TraduzirIntent"),
    ("traduzir ", "TraduzirIntent"),
    ("traduza ", "TraduzirIntent"),
    ("traduz ", "TraduzirIntent"),
    ("me resuma ", "ResumirIntent"),
    ("me resume ", "ResumirIntent"),
    ("resumir ", "ResumirIntent"),
    ("resuma ", "ResumirIntent"),
    ("resume ", "ResumirIntent"),
    ("me explicar ", "ExplicarIntent"),
    ("me explique ", "ExplicarIntent"),
    ("me explica ", "ExplicarIntent"),
    ("explicar ", "ExplicarIntent"),
    ("explique ", "ExplicarIntent"),
    ("explica ", "ExplicarIntent"),
    ("pesquisar ", "PesquisarIntent"),
    ("pesquise ", "PesquisarIntent"),
    ("pesquisa ", "PesquisarIntent"),
    ("buscar ", "PesquisarIntent"),
    ("busque ", "PesquisarIntent"),
    ("busca ", "PesquisarIntent"),
    ("procurar ", "PesquisarIntent"),
    ("procure ", "PesquisarIntent"),
    ("procura ", "PesquisarIntent"),
    ("quero saber ", "PerguntarIntent"),
    ("me dizer ", "PerguntarIntent"),
    ("me diz ", "PerguntarIntent"),
    ("me falar ", "PerguntarIntent"),
    ("me fala ", "PerguntarIntent"),
    ("me conta ", "PerguntarIntent"),
    ("perguntar ", "PerguntarIntent"),
    ("pergunta ", "PerguntarIntent"),
    ("responder ", "PerguntarIntent"),
    ("responde ", "PerguntarIntent"),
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
        "chama sua irmã",
        "chama sua gêmea",
        "devolve pra sua irmã",
        "tchau gêmea",
        "valeu gêmea",
        "tchau gemini",
        "valeu gemini",
    }
)
_REPEAT_COMMANDS = frozenset({"repetir", "repita", "repete"})
_HELP_COMMANDS = frozenset({"ajuda", "socorro"})
_STOP_COMMANDS = frozenset({"sair", "parar", "cancelar", "tchau"})
_ALEXA_NAME_TAG_RE = re.compile(r"<alexa:name\b[^>]*/>")
_XML_TAG_RE = re.compile(r"<[^>]+>")


def _ssml_to_plain_speech(ssml: str, fallback_name: str = "") -> str:
    """Converte SSML da Alexa em texto limpo para leitura local no terminal/TTS."""
    replaced = _ALEXA_NAME_TAG_RE.sub(fallback_name or "", ssml)
    without_tags = _XML_TAG_RE.sub("", replaced)
    unescaped = html.unescape(without_tags)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", unescaped)
    return re.sub(r"\s+", " ", cleaned).strip()


def _speak_local_tts(
    ssml: str,
    *,
    voice_name: str = "",
    fallback_name: str = "",
) -> None:
    """Reproduz a resposta em voz alta no Windows usando SAPI nativo sem custo de API."""
    if sys.platform != "win32":
        return
    plain = _ssml_to_plain_speech(ssml, fallback_name=fallback_name)
    if not plain:
        return
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$t = if ($env:_SIM_VOICE_GENDER -eq 'Male') { 'Daniel' } else { 'Maria' }; "
        "$v = $s.GetInstalledVoices() | Where-Object { "
        "$_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pt-BR' "
        "-and $_.VoiceInfo.Name -like \"*$t*\" } | Select-Object -First 1; "
        "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; "
        "$s.Speak($env:_SIM_SPEECH_TEXT)"
    )
    tts_env = dict(os.environ)
    tts_env["_SIM_SPEECH_TEXT"] = plain
    tts_env["_SIM_VOICE_GENDER"] = "Male" if voice_name == "Ricardo" else "Female"
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            env=tts_env,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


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
            "usageMetadata": {
                "promptTokenCount": 42,
                "candidatesTokenCount": 24,
                "thoughtsTokenCount": 18,
            },
        }
        return HttpResponse(status_code=200, body=json.dumps(body, ensure_ascii=False))


def _strip_inline_env_comment(raw_value: str) -> str:
    val = raw_value.strip()
    if len(val) >= 2 and val[0] in ('"', "'") and val[-1] == val[0]:
        return val[1:-1]
    if " #" in val:
        val = val.split(" #", 1)[0].rstrip()
    return val.strip('"').strip("'")


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        cleaned_value = _strip_inline_env_comment(value)
        if key and key not in os.environ:
            os.environ[key] = cleaned_value


def _route_utterance(text: str) -> tuple[str, str | None]:
    stripped = text.strip()
    lowered = stripped.lower()
    for prefix, intent_name in _PHRASE_PREFIX_MAP:
        bare = prefix.strip()
        if lowered == bare:
            return intent_name, None
        if lowered.startswith(prefix):
            remainder = stripped[len(prefix) :].strip()
            return intent_name, remainder or None
    return "ConversaLivreIntent", stripped


def _print_reply(
    reply: SkillReply,
    *,
    speak_audio: bool = False,
    voice_name: str = "",
    fallback_name: str = "",
) -> None:
    print(f"\n[Alexa SSML Fala ({len(reply.speech)} chars)]: {reply.speech}")
    print(f"[App Card - {reply.card_title}]:\n{reply.card_content}")
    if reply.reprompt and not reply.should_end_session:
        print(f"[Reprompt]: {reply.reprompt}")
    print("-" * 60)
    if speak_audio:
        _speak_local_tts(reply.speech, voice_name=voice_name, fallback_name=fallback_name)


def run_simulator(
    use_mock: bool,
    cli_name: str | None = None,
    cli_person_id: str | None = None,
    speak_audio: bool = False,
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
    memory_store = UserMemoryStore(config=config) if config.enable_persistent_memory else None
    service = AssistantService(
        config=config,
        gemini_client=client,
        conversation=conversation,
        memory_store=memory_store,
    )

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
    tts_opts: dict[str, Any] = {
        "speak_audio": speak_audio,
        "voice_name": config.voice_name,
        "fallback_name": display_name or "",
    }
    _print_reply(service.handle_launch(speaker=speaker), **tts_opts)

    while True:
        try:
            raw_input = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            _print_reply(service.handle_stop(speaker=speaker), **tts_opts)
            break

        if not raw_input:
            continue

        normalized = raw_input.lower()
        if normalized in _HANDOFF_COMMANDS:
            _print_reply(service.handle_handoff_to_alexa(speaker=speaker), **tts_opts)
            break
        if normalized in _STOP_COMMANDS:
            _print_reply(service.handle_stop(speaker=speaker), **tts_opts)
            break
        if normalized in _CLEAR_COMMANDS:
            _print_reply(
                service.handle_clear_history(session_attributes, speaker=speaker),
                **tts_opts,
            )
            continue
        if normalized in _REPEAT_COMMANDS:
            _print_reply(
                service.handle_repeat(session_attributes, speaker=speaker),
                **tts_opts,
            )
            continue
        if normalized in _HELP_COMMANDS:
            _print_reply(service.handle_help(), **tts_opts)
            continue

        intent_name, slot_value = _route_utterance(raw_input)
        reply = service.handle_query(intent_name, slot_value, session_attributes, speaker=speaker)
        _print_reply(reply, **tts_opts)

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
    parser.add_argument(
        "--speak",
        action="store_true",
        help="Lê as respostas em voz alta no Windows (voz masculina pt-BR sem gastar API).",
    )
    args = parser.parse_args()
    return run_simulator(
        use_mock=args.mock,
        cli_name=args.name,
        cli_person_id=args.person_id,
        speak_audio=args.speak,
    )


if __name__ == "__main__":
    raise SystemExit(main())
