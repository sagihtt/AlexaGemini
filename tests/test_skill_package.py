"""Garante sincronia contínua entre os arquivos da skill e o parser Python."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401

from validate_skill import validate_skill_package

REPO_ROOT = Path(__file__).resolve().parent.parent


class SkillPackageTest(unittest.TestCase):
    def test_skill_package_is_valid_and_synced_with_python_intents(self) -> None:
        errors = validate_skill_package(REPO_ROOT)
        self.assertEqual(errors, [])

    def test_validator_detects_unmatched_example_phrase_and_missing_permission(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copytree(REPO_ROOT / "skill-package", tmp_root / "skill-package")
            shutil.copytree(REPO_ROOT / "infrastructure", tmp_root / "infrastructure")
            shutil.copy2(REPO_ROOT / "ask-resources.json", tmp_root / "ask-resources.json")

            skill_json = tmp_root / "skill-package" / "skill.json"
            data = json.loads(skill_json.read_text(encoding="utf-8"))
            data["manifest"]["permissions"] = [{"name": "alexa::person_id:read"}]
            data["manifest"]["publishingInformation"]["locales"]["pt-BR"]["examplePhrases"].append(
                "Alexa, peça ao assistente gemini para cantarolar uma ópera"
            )
            skill_json.write_text(json.dumps(data), encoding="utf-8")

            errors = validate_skill_package(tmp_root)
            self.assertTrue(any("alexa::profile:given_name:read" in e for e in errors))
            self.assertTrue(any("cantarolar uma ópera" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
