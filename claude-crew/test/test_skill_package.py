"""Validate the distributable skill, including paths after copying it elsewhere.

Frontmatter and manifest rules are checked repo-wide by scripts/validate_monorepo.py
and the official skills-ref validator; these tests cover what is specific to claude-crew.
"""

import json
import re
import shutil
import subprocess
import sys

from test_runner import ROOT, RelayHarness

SKILL = ROOT / "skills" / "claude-crew"


class SkillPackageTests(RelayHarness):
    def test_linked_files_and_icons_stay_inside_the_skill(self):
        text = (SKILL / "SKILL.md").read_text()
        targets = re.findall(r"\]\(((?:references|assets|scripts)/[^)#]+)\)", text)
        self.assertIn("references/hosts.md", targets)
        self.assertIn("references/task-contract.md", targets)
        ui = (SKILL / "agents" / "openai.yaml").read_text()
        self.assertIn("$claude-crew", ui)
        targets += re.findall(r'icon_(?:small|large):\s*"\./([^"]+)"', ui)
        for target in targets:
            path = (SKILL / target).resolve()
            self.assertIn(SKILL.resolve(), path.parents, target)
            self.assertTrue(path.is_file(), target)

    def test_codex_is_never_the_assumed_caller(self):
        # Codex appears only as one host among several.
        for path in (SKILL / "SKILL.md", SKILL / "references" / "task-contract.md"):
            self.assertNotRegex(path.read_text(), r"Codex (?:sends|checks|writes|verifies|'s verdict)")

    def test_copied_skill_runs_background_without_repository_resources(self):
        copied = self.tmp / "installed skill with spaces"
        shutil.copytree(SKILL, copied, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        entry = copied / "scripts" / "relay.py"
        proc = subprocess.run([sys.executable, str(entry), "run", "--mode", "review", "--background",
                               "--cwd", str(self.repo), "--brief", "-"],
                              input="Review README.md.", cwd=copied, env=self.env,
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        run = json.loads(proc.stdout)
        self.assertEqual(run["cwd"], str(self.repo))
        proc = subprocess.run([sys.executable, str(entry), "status", run["run_id"], "--wait", "15"],
                              cwd=copied, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "completed")

    def test_skill_folder_is_never_the_default_working_folder(self):
        # Some hosts run commands from the skill's own folder; --cwd must then be explicit.
        copied = self.tmp / "skill"
        shutil.copytree(SKILL, copied, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for folder in (copied, copied / "scripts"):
            proc = subprocess.run([sys.executable, str(copied / "scripts" / "relay.py"), "run", "--mode", "review",
                                   "--brief", "-"], input="Review.", cwd=folder, env=self.env,
                                  capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("--cwd", json.loads(proc.stdout)["error"])
        self.assertFalse(self.log.exists())
