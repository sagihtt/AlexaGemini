"""Gera os pacotes .zip prontos para Import Code na Alexa-Hosted (Python)."""

from __future__ import annotations

import ast
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LAMBDA_DIR = ROOT_DIR / "lambda"
ENV_PATH = ROOT_DIR / ".env"
DIST_DIR = ROOT_DIR / "dist"


def load_dotenv_map(env_path: Path) -> dict[str, str]:
    """Lê pares KEY=VALUE do arquivo .env sem imprimir ou expor valores."""
    if not env_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        parsed[key.strip()] = value.strip()
    return parsed


def build_local_secrets_source(
    api_key: str,
    *,
    person_profiles_raw: str = "",
    google_tts_enabled: bool = False,
    google_tts_voice: str = "pt-BR-Neural2-B",
    google_tts_api_key: str = "",
) -> str:
    """Gera o conteúdo de lambda/local_secrets.py compatível com Python 3.8."""
    source = (
        '"""Segredos locais gerados para deploy via Alexa-Hosted Python."""\n\n'
        f"GEMINI_API_KEY = {api_key!r}\n\n"
        f"GOOGLE_TTS_ENABLED = {google_tts_enabled!r}\n"
        f"GOOGLE_TTS_VOICE = {google_tts_voice!r}\n"
        f"GOOGLE_TTS_API_KEY = {google_tts_api_key!r}\n\n"
        f"PERSON_PROFILES = {person_profiles_raw!r}\n"
    )
    ast.parse(source)
    return source


def build_zip_package(
    output_zip: Path,
    *,
    api_key: str,
    person_profiles_raw: str = "",
    google_tts_enabled: bool = False,
    google_tts_voice: str = "pt-BR-Neural2-B",
    google_tts_api_key: str = "",
) -> list[str]:
    """Cria um arquivo .zip contendo a pasta raiz `lambda/` exigida pela Alexa."""
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    secrets_source = build_local_secrets_source(
        api_key,
        person_profiles_raw=person_profiles_raw,
        google_tts_enabled=google_tts_enabled,
        google_tts_voice=google_tts_voice,
        google_tts_api_key=google_tts_api_key,
    )

    static_files = [
        LAMBDA_DIR / "lambda_function.py",
        *sorted((LAMBDA_DIR / "src").glob("*.py")),
    ]

    base_requirements = (LAMBDA_DIR / "requirements.txt").read_text(encoding="utf-8").strip()
    if google_tts_enabled:
        requirements_source = f"{base_requirements}\nlameenc==1.8.2\n"
    else:
        requirements_source = f"{base_requirements}\n"

    entries: list[str] = []
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in static_files:
            arcname = f"lambda/{file_path.relative_to(LAMBDA_DIR).as_posix()}"
            zf.write(file_path, arcname)
            entries.append(arcname)

        req_arcname = "lambda/requirements.txt"
        zf.writestr(req_arcname, requirements_source.encode("utf-8"))
        entries.append(req_arcname)

        secrets_arcname = "lambda/local_secrets.py"
        zf.writestr(secrets_arcname, secrets_source.encode("utf-8"))
        entries.append(secrets_arcname)

    for entry in entries:
        if not entry.startswith("lambda/"):
            raise ValueError(f"Entrada fora da pasta raiz lambda/: {entry}")

    return sorted(entries)


def main() -> int:
    env_vars = load_dotenv_map(ENV_PATH)
    api_key = env_vars.get("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "COLE_SUA_CHAVE_AQUI":
        print("ERRO: GEMINI_API_KEY ausente ou placeholder em .env.", file=sys.stderr)
        return 1

    person_profiles_raw = env_vars.get("ALEXA_PERSON_PROFILES", "").strip()
    google_tts_voice = env_vars.get("GOOGLE_TTS_VOICE", "").strip() or "pt-BR-Neural2-B"
    google_tts_api_key = env_vars.get("GOOGLE_TTS_API_KEY", "").strip()

    targets = (
        ("Voz nativa da Alexa + Sound Library", DIST_DIR / "alexa-hosted-lambda.zip", False),
        (
            f"Google Cloud Neural TTS ({google_tts_voice}) + S3 Cache",
            DIST_DIR / "alexa-hosted-lambda-google-tts.zip",
            True,
        ),
    )

    for label, zip_path, tts_enabled in targets:
        members = build_zip_package(
            zip_path,
            api_key=api_key,
            person_profiles_raw=person_profiles_raw,
            google_tts_enabled=tts_enabled,
            google_tts_voice=google_tts_voice,
            google_tts_api_key=google_tts_api_key,
        )
        print(f"OK [{label}]: {zip_path.relative_to(ROOT_DIR)} ({len(members)} arquivos)")
        for member in members:
            print(f"  - {member}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
