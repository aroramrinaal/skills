"""Validate the distributable skill, including running it after copying it elsewhere.

Frontmatter and manifest rules are checked repo-wide by scripts/validate_monorepo.py and the
official skills-ref validator; these tests cover what is specific to mca-crew.
"""

import ast
import json
import re
import shutil
import subprocess
import sys

from test_runner import SKILL, RelayHarness

LIB = SKILL / "scripts" / "mca_crew_lib"


class SkillPackageTests(RelayHarness):
    def test_linked_files_and_icons_stay_inside_the_skill(self):
        text = (SKILL / "SKILL.md").read_text()
        targets = re.findall(r"\]\(((?:references|assets|scripts)/[^)#]+)\)", text)
        self.assertIn("references/hosts.md", targets)
        self.assertIn("references/task-contract.md", targets)
        ui = (SKILL / "agents" / "openai.yaml").read_text()
        self.assertIn("$mca-crew", ui)
        targets += re.findall(r'icon_(?:small|large):\s*"\./([^"]+)"', ui)
        for target in targets:
            path = (SKILL / target).resolve()
            self.assertIn(SKILL.resolve(), path.parents, target)
            self.assertTrue(path.is_file(), target)

    def test_no_single_caller_is_assumed(self):
        for path in (SKILL / "SKILL.md", SKILL / "references" / "task-contract.md"):
            self.assertNotRegex(path.read_text(), r"(?:Codex|Claude Code|Antigravity) (?:sends|checks|writes|verifies)")

    def test_package_stays_modular(self):
        # The entry point only wires up the package; every module is listed in the package's map.
        entry = (SKILL / "scripts" / "relay.py").read_text()
        self.assertLess(len(entry.splitlines()), 60)
        documented = (LIB / "__init__.py").read_text()
        for module in LIB.glob("*.py"):
            if module.name != "__init__.py":
                self.assertIn(f"  {module.stem} ", documented, module.name)
                self.assertLess(len(module.read_text().splitlines()), 260, module.name)
        # Only standard-library imports outside the package.
        stdlib = set(sys.stdlib_module_names)
        for module in LIB.glob("*.py"):
            for node in ast.walk(ast.parse(module.read_text())):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    self.assertIn(name.split(".")[0], stdlib | {"__future__"}, f"{module.name}: {name}")

    def test_copied_skill_runs_background_without_repository_resources(self):
        copied = self.tmp / "installed skill with spaces"
        shutil.copytree(SKILL, copied, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        entry = copied / "scripts" / "relay.py"
        proc = subprocess.run([sys.executable, "-I", str(entry), "run", "--mode", "review", "--background",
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
        self.assertFalse(list(copied.rglob("__pycache__")), "the relay must not write bytecode into the skill")

    def test_skill_folder_is_never_the_default_working_folder(self):
        copied = self.tmp / "skill"
        shutil.copytree(SKILL, copied, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for folder in (copied, copied / "scripts"):
            proc = subprocess.run([sys.executable, str(copied / "scripts" / "relay.py"), "run", "--mode", "review",
                                   "--brief", "-"], input="Review.", cwd=folder, env=self.env,
                                  capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("--cwd", json.loads(proc.stdout)["error"])
        self.assertEqual(self.runs(), [])
