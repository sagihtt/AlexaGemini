"""Valida integridade dos arquivos Alexa Skill Package contra o código Python."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LAMBDA_DIR = REPO_ROOT / "lambda"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))

from src.intent_parser import INTENT_PREFIXES  # noqa: E402

REQUIRED_BUILTIN_INTENTS = frozenset(
    {
        "AMAZON.CancelIntent",
        "AMAZON.HelpIntent",
        "AMAZON.StopIntent",
        "AMAZON.NavigateHomeIntent",
        "AMAZON.FallbackIntent",
        "AMAZON.RepeatIntent",
    }
)
ALLOWED_SLOTLESS_CUSTOM_INTENTS = frozenset(
    {"LimparContextoIntent", "DevolverAlexaIntent"}
)
_INVOCATION_RE = re.compile(r"^[a-záàâãéêíóôõúç]+(?:\s+[a-záàâãéêíóôõúç]+)+$")


def validate_skill_package(repo_root: Path = REPO_ROOT) -> list[str]:
    """Retorna lista de erros encontrados em skill.json e pt-BR.json."""
    errors: list[str] = []
    skill_path = repo_root / "skill-package" / "skill.json"
    model_path = repo_root / "skill-package" / "interactionModels" / "custom" / "pt-BR.json"

    if not skill_path.is_file():
        return [f"Arquivo ausente: {skill_path}"]
    if not model_path.is_file():
        return [f"Arquivo ausente: {model_path}"]

    try:
        skill_data = json.loads(skill_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"JSON inválido em skill.json: {exc}"]

    try:
        model_data = json.loads(model_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"JSON inválido em pt-BR.json: {exc}"]

    locales = (
        skill_data.get("manifest", {})
        .get("publishingInformation", {})
        .get("locales", {})
    )
    pt_br = locales.get("pt-BR")
    if not isinstance(pt_br, dict):
        errors.append("skill.json: locale 'pt-BR' ausente em manifest.publishingInformation.locales.")
    else:
        for field in ("name", "summary", "description"):
            if not isinstance(pt_br.get(field), str) or not pt_br[field].strip():
                errors.append(f"skill.json: campo pt-BR.{field} vazio ou ausente.")
        examples = pt_br.get("examplePhrases")
        if not isinstance(examples, list) or not examples:
            errors.append("skill.json: pt-BR.examplePhrases precisa ter ao menos um exemplo.")

    raw_permissions = skill_data.get("manifest", {}).get("permissions", [])
    permission_names = {
        p.get("name") for p in raw_permissions if isinstance(p, dict) and isinstance(p.get("name"), str)
    }
    if "alexa::person_id:read" not in permission_names:
        errors.append("skill.json: permissão 'alexa::person_id:read' ausente em manifest.permissions.")

    lang_model = model_data.get("interactionModel", {}).get("languageModel", {})
    invocation = lang_model.get("invocationName", "")
    if not isinstance(invocation, str) or not _INVOCATION_RE.match(invocation):
        errors.append(
            f"pt-BR.json: invocationName inválido ({invocation!r}); "
            "use ao menos duas palavras em minúsculas sem números ou pontuação."
        )

    intents = lang_model.get("intents")
    if not isinstance(intents, list):
        errors.append("pt-BR.json: campo 'intents' ausente ou inválido.")
        return errors

    seen_intents: set[str] = set()
    seen_samples: dict[str, str] = {}

    for intent in intents:
        if not isinstance(intent, dict):
            errors.append("pt-BR.json: entrada de intent inválida.")
            continue
        name = intent.get("name", "")
        if not isinstance(name, str) or not name:
            errors.append("pt-BR.json: intent sem nome.")
            continue
        if name in seen_intents:
            errors.append(f"pt-BR.json: intent duplicado: {name}.")
        seen_intents.add(name)

        samples = intent.get("samples", [])
        if not isinstance(samples, list):
            errors.append(f"pt-BR.json: samples inválido em {name}.")
            continue

        for sample in samples:
            normalized = sample.strip().lower()
            if normalized.startswith("alexa ") or normalized == "alexa":
                errors.append(
                    f"pt-BR.json: utterance {sample!r} em {name} não deve começar com a wake word 'alexa'."
                )
            if normalized in seen_samples:
                errors.append(
                    f"pt-BR.json: utterance duplicada {sample!r} entre {seen_samples[normalized]} e {name}."
                )
            else:
                seen_samples[normalized] = name

        if name.startswith("AMAZON."):
            continue

        if name in ALLOWED_SLOTLESS_CUSTOM_INTENTS:
            if not samples:
                errors.append(f"pt-BR.json: {name} precisa de ao menos uma sample utterance.")
            continue

        if name not in INTENT_PREFIXES:
            errors.append(
                f"pt-BR.json: intent customizado '{name}' não existe em INTENT_PREFIXES nem em ALLOWED_SLOTLESS_CUSTOM_INTENTS."
            )
            continue

        slots = intent.get("slots", [])
        search_slots = [
            s
            for s in slots
            if isinstance(s, dict) and s.get("name") == "pergunta" and s.get("type") == "AMAZON.SearchQuery"
        ]
        if len(search_slots) != 1:
            errors.append(
                f"pt-BR.json: {name} deve definir exatamente um slot 'pergunta' do tipo AMAZON.SearchQuery."
            )

        if not samples:
            errors.append(f"pt-BR.json: {name} não possui sample utterances.")

        for sample in samples:
            if "{pergunta}" not in sample:
                errors.append(f"pt-BR.json: utterance {sample!r} em {name} precisa conter '{{pergunta}}'.")
            carrier = sample.replace("{pergunta}", "").strip()
            if not carrier:
                errors.append(
                    f"pt-BR.json: utterance {sample!r} em {name} usa AMAZON.SearchQuery sem palavra de contexto."
                )

    missing_builtins = REQUIRED_BUILTIN_INTENTS - seen_intents
    if missing_builtins:
        errors.append(f"pt-BR.json: intents nativos obrigatórios ausentes: {sorted(missing_builtins)}.")

    missing_query_intents = set(INTENT_PREFIXES) - seen_intents
    if missing_query_intents:
        errors.append(
            f"pt-BR.json: intents do Python ausentes no modelo de voz: {sorted(missing_query_intents)}."
        )

    return errors


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    errors = validate_skill_package(REPO_ROOT)
    if errors:
        print("Falha na validação da skill:")
        for err in errors:
            print(f" - {err}")
        return 1

    print(
        f"OK: skill.json e pt-BR.json validados com sucesso "
        f"({len(INTENT_PREFIXES)} intents de pergunta + controle sincronizados)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
