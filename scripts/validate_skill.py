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
REQUIRED_PERMISSIONS = frozenset(
    {
        "alexa::person_id:read",
        "alexa::profile:given_name:read",
    }
)
ALLOWED_SLOTLESS_CUSTOM_INTENTS = frozenset(
    {
        "LimparContextoIntent",
        "DevolverAlexaIntent",
        "ConsultarMemoriaIntent",
        "EsquecerMemoriaIntent",
    }
)
ALLOWED_SLOTTED_CONTROL_INTENTS = frozenset({"LembrarFatoIntent"})
_INVOCATION_RE = re.compile(r"^[a-záàâãéêíóôõúç]+(?:\s+[a-záàâãéêíóôõúç]+)+$")


def _validate_example_phrases(
    examples: list[str],
    invocation: str,
    carrier_prefixes: list[str],
    exact_utterances: set[str],
) -> list[str]:
    """Garante que cada frase de exemplo do manifesto case com a invocação e o modelo."""
    errors: list[str] = []
    inv = invocation.strip().lower()
    if not inv:
        return errors

    launch_forms = {
        f"alexa, abrir {inv}",
        f"alexa, abra {inv}",
        f"alexa, abre {inv}",
        f"alexa, abrir o {inv}",
        f"alexa, abra o {inv}",
        f"alexa, iniciar {inv}",
    }
    one_shot_connectors = (
        f"alexa, pergunte ao {inv} ",
        f"alexa, pergunta ao {inv} ",
        f"alexa, peça ao {inv} para ",
        f"alexa, peça para o {inv} ",
        f"alexa, diga ao {inv} para ",
        f"alexa, fale com o {inv} para ",
    )

    for raw in examples:
        if not isinstance(raw, str) or not raw.strip():
            errors.append("skill.json: frase vazia em pt-BR.examplePhrases.")
            continue
        norm = " ".join(raw.strip().lower().split())
        if inv not in norm:
            errors.append(
                f"skill.json: examplePhrase {raw!r} não contém invocationName {invocation!r}."
            )
            continue
        if norm in launch_forms:
            continue

        tail: str | None = None
        for conn in one_shot_connectors:
            if norm.startswith(conn):
                tail = norm[len(conn) :].strip()
                break

        if tail is None:
            continue

        matches_slotless = tail in exact_utterances
        matches_query = any(tail.startswith(f"{carrier} ") for carrier in carrier_prefixes)
        if not (matches_slotless or matches_query):
            errors.append(
                f"skill.json: trecho {tail!r} de examplePhrase {raw!r} "
                "não casa com nenhuma sample utterance em pt-BR.json."
            )

    return errors


def validate_skill_package(repo_root: Path = REPO_ROOT) -> list[str]:
    """Retorna lista de erros encontrados em skill.json, ask-resources.json e pt-BR.json."""
    errors: list[str] = []
    skill_path = repo_root / "skill-package" / "skill.json"
    model_path = repo_root / "skill-package" / "interactionModels" / "custom" / "pt-BR.json"
    ask_res_path = repo_root / "ask-resources.json"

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

    if ask_res_path.is_file():
        try:
            ask_data = json.loads(ask_res_path.read_text(encoding="utf-8"))
            infra = (
                ask_data.get("profiles", {})
                .get("default", {})
                .get("skillInfrastructure", {})
            )
            if infra.get("type") == "@ask-cli/cfn-deployer":
                tpl_rel = infra.get("userConfig", {}).get("templatePath", "")
                if not tpl_rel or not (repo_root / tpl_rel).is_file():
                    errors.append(
                        "ask-resources.json: templatePath ausente ou arquivo inexistente "
                        "para @ask-cli/cfn-deployer."
                    )
        except json.JSONDecodeError as exc:
            errors.append(f"JSON inválido em ask-resources.json: {exc}")

    locales = (
        skill_data.get("manifest", {})
        .get("publishingInformation", {})
        .get("locales", {})
    )
    pt_br = locales.get("pt-BR")
    examples: list[str] = []
    if not isinstance(pt_br, dict):
        errors.append(
            "skill.json: locale 'pt-BR' ausente em manifest.publishingInformation.locales."
        )
    else:
        for field in ("name", "summary", "description"):
            if not isinstance(pt_br.get(field), str) or not pt_br[field].strip():
                errors.append(f"skill.json: campo pt-BR.{field} vazio ou ausente.")
        raw_examples = pt_br.get("examplePhrases")
        if not isinstance(raw_examples, list) or not raw_examples:
            errors.append("skill.json: pt-BR.examplePhrases precisa ter ao menos um exemplo.")
        else:
            examples = raw_examples

    raw_permissions = skill_data.get("manifest", {}).get("permissions", [])
    permission_names = {
        p.get("name")
        for p in raw_permissions
        if isinstance(p, dict) and isinstance(p.get("name"), str)
    }
    for req_perm in sorted(REQUIRED_PERMISSIONS):
        if req_perm not in permission_names:
            errors.append(
                f"skill.json: permissão '{req_perm}' ausente em manifest.permissions."
            )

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

    raw_types = lang_model.get("types", [])
    custom_slot_types: set[str] = set()
    if isinstance(raw_types, list):
        for slot_type in raw_types:
            if not isinstance(slot_type, dict):
                continue
            type_name = slot_type.get("name", "")
            type_values = slot_type.get("values", [])
            has_valid_values = isinstance(type_values, list) and bool(type_values)
            if isinstance(type_name, str) and type_name and has_valid_values:
                custom_slot_types.add(type_name)

    seen_intents: set[str] = set()
    seen_samples: dict[str, str] = {}
    carrier_prefixes: list[str] = []
    exact_utterances: set[str] = set()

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
                    f"pt-BR.json: utterance {sample!r} em {name} "
                    "não deve começar com a wake word 'alexa'."
                )
            if normalized in seen_samples:
                prev_intent = seen_samples[normalized]
                errors.append(
                    f"pt-BR.json: utterance duplicada {sample!r} entre {prev_intent} e {name}."
                )
            else:
                seen_samples[normalized] = name

        if name.startswith("AMAZON."):
            continue

        if name in ALLOWED_SLOTLESS_CUSTOM_INTENTS:
            if not samples:
                errors.append(f"pt-BR.json: {name} precisa de ao menos uma sample utterance.")
            for sample in samples:
                exact_utterances.add(sample.strip().lower())
            continue

        if name not in INTENT_PREFIXES and name not in ALLOWED_SLOTTED_CONTROL_INTENTS:
            errors.append(
                f"pt-BR.json: intent customizado '{name}' não existe em INTENT_PREFIXES "
                "nem nos intents de controle/memória."
            )
            continue

        slots = intent.get("slots", [])
        allowed_slot_types = {"AMAZON.SearchQuery"} | custom_slot_types
        search_slots = [
            s
            for s in slots
            if isinstance(s, dict)
            and (
                (s.get("name") == "pergunta" and s.get("type") == "AMAZON.SearchQuery")
                or (s.get("name") == "frase" and s.get("type") in custom_slot_types)
            )
            and s.get("type") in allowed_slot_types
        ]
        if len(search_slots) != 1:
            errors.append(
                f"pt-BR.json: {name} deve definir exatamente um slot 'pergunta' "
                "(AMAZON.SearchQuery) ou 'frase' (slot customizado válido)."
            )

        slot_name = (
            search_slots[0].get("name", "pergunta") if len(search_slots) == 1 else "pergunta"
        )
        slot_type_name = (
            search_slots[0].get("type", "AMAZON.SearchQuery")
            if len(search_slots) == 1
            else "AMAZON.SearchQuery"
        )
        placeholder = f"{{{slot_name}}}"

        if not samples:
            errors.append(f"pt-BR.json: {name} não possui sample utterances.")

        for sample in samples:
            if placeholder not in sample:
                errors.append(
                    f"pt-BR.json: utterance {sample!r} em {name} precisa conter '{placeholder}'."
                )
            carrier = sample.replace(placeholder, "").strip().lower()
            if not carrier and slot_type_name == "AMAZON.SearchQuery":
                errors.append(
                    f"pt-BR.json: utterance {sample!r} em {name} "
                    "usa AMAZON.SearchQuery sem palavra de contexto."
                )
            elif carrier:
                carrier_prefixes.append(carrier)

    missing_builtins = REQUIRED_BUILTIN_INTENTS - seen_intents
    if missing_builtins:
        missing_list = sorted(missing_builtins)
        errors.append(f"pt-BR.json: intents nativos obrigatórios ausentes: {missing_list}.")

    missing_query_intents = set(INTENT_PREFIXES) - seen_intents
    if missing_query_intents:
        missing_q = sorted(missing_query_intents)
        errors.append(f"pt-BR.json: intents do Python ausentes no modelo de voz: {missing_q}.")

    if examples and isinstance(invocation, str):
        errors.extend(
            _validate_example_phrases(examples, invocation, carrier_prefixes, exact_utterances)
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
        f"OK: skill.json, ask-resources.json e pt-BR.json validados com sucesso "
        f"({len(INTENT_PREFIXES)} intents de pergunta + controle sincronizados)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
