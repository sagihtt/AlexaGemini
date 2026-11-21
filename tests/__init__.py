"""Configuração de importação para os testes unitários."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LAMBDA_DIR = REPO_ROOT / "lambda"
SCRIPTS_DIR = REPO_ROOT / "scripts"

for path in (LAMBDA_DIR, SCRIPTS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
