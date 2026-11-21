"""Garante sincronia contínua entre os arquivos da skill e o parser Python."""

from __future__ import annotations

import unittest
from pathlib import Path

import tests  # noqa: F401
from validate_skill import validate_skill_package

REPO_ROOT = Path(__file__).resolve().parent.parent


class SkillPackageTest(unittest.TestCase):
    def test_skill_package_is_valid_and_synced_with_python_intents(self) -> None:
        errors = validate_skill_package(REPO_ROOT)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
