"""Tests for scripts/relay.py. A fake `mca` stands in for Minimal Coding Agent, so no model is called.

Run with: python3 -m unittest discover -s mca-crew/test
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "mca-crew"
SCRIPTS = SKILL / "scripts"
RELAY = SCRIPTS / "relay.py"
FAKE_MCA = ROOT / "test" / "fixtures" / "fake_mca.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from mca_crew_lib.hosts import CURSOR_HINT, HOSTS  # noqa: E402

# Variables that change host detection or what the relay passes on; tests often run inside an agent.
AMBIENT = {
    CURSOR_HINT, *(name for _, _, id_vars, presence_vars in HOSTS for name in id_vars + presence_vars),
    "MCA_CREW_HOST", "MCA_CREW_HOST_SESSION", "MCA_CREW_DEPTH", "MCA_CREW_MAX_DEPTH", "MCA_CREW_CONFIG",
    "MCA_CREW_DATA_DIR", "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "MCA_CLAUDE_COMPAT", "MCA_NO_SESSION",
    "MCA_COMPACT_AT", "MCA_TAGS",
}


class RelayHarness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        shim = self.tmp / "mca"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MCA}" "$@"\n')
        shim.chmod(0o755)
        self.log = self.tmp / "mca-calls.jsonl"
        # Most tests inspect the whole record; test_fast_path.py covers the short default view.
        self.env = dict(os.environ, MCA_CREW_HOME=str(self.tmp / "crew"), MCA_CREW_BIN=str(shim),
                        FAKE_MCA_LOG=str(self.log), MCA_CREW_OUTPUT="full")
        for name in list(self.env):
            if name in AMBIENT or name.startswith("CLAUDE_CODE_") or name.startswith("FAKE_MCA_") and name != "FAKE_MCA_LOG":
                self.env.pop(name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "README.md").write_text("hello\n")
        self.git("add", "README.md")
        self.git("-c", "user.name=Crew Test", "-c", "user.email=crew@example.com",
                 "-c", "commit.gpgsign=false", "commit", "-q", "-m", "init")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout

    def relay(self, *args, brief="Review README.md for typos.", **env):
        proc = subprocess.run(
            [sys.executable, str(RELAY), *args],
            input=brief, capture_output=True, text=True, cwd=self.repo, env=dict(self.env, **env), timeout=120,
        )
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            self.fail(f"relay printed no JSON (exit {proc.returncode}): {proc.stdout!r} {proc.stderr!r}")

    def review(self, *args, **env):
        code, record = self.relay("run", "--mode", "review", "--brief", "-", *args, **env)
        self.assertEqual(code, 0, record)
        return record

    def runs(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def last_argv(self):
        return self.runs()[-1]["argv"]

    @staticmethod
    def flag(argv, name):
        return argv[argv.index(name) + 1]

    @staticmethod
    def flags(argv, name):
        return [argv[i + 1] for i, part in enumerate(argv[:-1]) if part == name]


class RelayTests(RelayHarness):
    def test_preflight_reads_mca_info_without_a_model_call(self):
        code, report = self.relay("preflight")
        self.assertEqual(code, 0, report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ready_providers"], ["openrouter", "deepseek", "sarvam"])
        self.assertEqual(report["default"], {"provider": "openrouter", "model": "glm-flash", "effort": "auto"})
        self.assertEqual(report["sandbox_backend"], "sandbox-exec")
        self.assertEqual(self.runs(), [])

    def test_preflight_refuses_an_mca_without_the_needed_features(self):
        code, report = self.relay("preflight", FAKE_MCA_FEATURES="json,bare")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("bash-allow" in note for note in report["notes"]))
        code, report = self.relay("preflight", FAKE_MCA_INFO_FAIL="1")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])

    def test_preflight_reports_missing_keys(self):
        code, report = self.relay("preflight", FAKE_MCA_NO_KEYS="1")
        self.assertEqual(code, 1)
        self.assertEqual(report["ready_providers"], [])
        code, report = self.relay("preflight", FAKE_MCA_DEFAULT_NO_KEY="1")
        self.assertEqual(code, 0)
        self.assertTrue(any("--provider deepseek" in note for note in report["notes"]), report["notes"])

    def test_models_lists_aliases_efforts_and_keys(self):
        code, listing = self.relay("models", "--ready-only", FAKE_MCA_DEFAULT_NO_KEY="1")
        self.assertEqual(code, 0, listing)
        self.assertNotIn("openrouter", listing["providers"])
        self.assertEqual(listing["providers"]["sarvam"]["models"]["sarvam-m"], "none low high")
        self.assertEqual(listing["providers"]["sarvam"]["currency"], "INR")
        code, listing = self.relay("models", "--ready-only", "--full", FAKE_MCA_DEFAULT_NO_KEY="1")
        self.assertNotIn("openrouter", {row["provider"] for row in listing["models"]})
        row = next(r for r in listing["models"] if r["alias"] == "sarvam-m")
        self.assertEqual(row["qualified"], "sarvam/sarvam-m")
        self.assertEqual(row["currency"], "INR")
        self.assertEqual(row["efforts"], ["none", "low", "high"])
        code, listing = self.relay("models", "--provider", "deepseek")
        self.assertEqual(list(listing["providers"]), ["deepseek"])
        self.assertEqual(list(listing["providers"]["deepseek"]["models"]), ["deepseek-chat"])

    def test_review_run_is_plan_mode_with_scoped_bash(self):
        record = self.review()
        self.assertEqual(record["status"], "completed")
        call = self.runs()[0]
        argv = call["argv"]
        self.assertEqual(call["stdin"], "Review README.md for typos.")
        self.assertEqual(argv[0], "run")
        self.assertEqual(argv[-1], "-")
        self.assertEqual(self.flag(argv, "--mode"), "plan")
        self.assertEqual(self.flag(argv, "--output-format"), "json")
        for switch in ("--bare", "--keep-incomplete", "--include-patch", "--scrub-env", "--recover-length"):
            self.assertIn(switch, argv)
        self.assertNotIn("write", self.flag(argv, "--tools").split(","))
        self.assertIn("skill", self.flag(argv, "--disallowed-tools").split(","))
        self.assertEqual(self.flag(argv, "--bash-permission"), "allow")
        self.assertIn("git log *", self.flags(argv, "--bash-allow"))
        self.assertIn("git commit *", self.flags(argv, "--bash-deny"))
        self.assertEqual(record["mca"]["session_id"], self.flag(argv, "--session-id"))
        self.assertEqual(self.flag(argv, "--title"), f"mca-crew · review · {record['run_id'][-4:]}")
        schema = Path(self.flag(argv, "--json-schema").lstrip("@"))
        self.assertEqual(json.loads(schema.read_text())["required"][0], "status")
        self.assertIn("through mca-crew", Path(self.flag(argv, "--append-system-prompt-file")).read_text())
        self.assertEqual(record["mca"]["permission_denials"], [
            {"tool": "bash", "input": "git push origin main", "rule": "git push *",
             "reason": 'Bash command denied by rule "git push *".'}])
        self.assertEqual(record["mca"]["cost"]["currency"], "USD")
        self.assertEqual(record["claimed"]["status"], "complete")
        self.assertIs(record["observed"]["read_only_violation"], False)
        self.assertEqual(record["verification"]["verdict"], "pending")
        self.assertNotIn("baseline", record)

    def test_review_flags_files_changed_during_the_run(self):
        record = self.review(FAKE_MCA_SCENARIO="edit")
        self.assertIs(record["observed"]["read_only_violation"], True)
        self.assertEqual(record["observed"]["changed_files"], ["crew-was-here.txt"])

    def test_implement_runs_in_a_new_worktree_and_keeps_the_patch(self):
        code, record = self.relay("run", "--mode", "implement", "--worktree", "fix-typo", "--allow", "pytest *",
                                  "--brief", "-", FAKE_MCA_SCENARIO="edit")
        self.assertEqual(code, 0, record)
        worktree = record["worktree"]
        self.assertEqual(worktree["branch"], "crew/fix-typo")
        self.assertEqual(worktree["base"], self.git("rev-parse", "HEAD").strip())
        call = self.runs()[0]
        self.assertEqual(Path(call["cwd"]).resolve(), Path(worktree["path"]).resolve())
        self.assertEqual(self.flag(call["argv"], "--mode"), "build")
        self.assertIn("edit", self.flag(call["argv"], "--tools").split(","))
        self.assertIn("pytest *", self.flags(call["argv"], "--bash-allow"))
        self.assertEqual(record["observed"]["changed_files"], ["crew-was-here.txt"])
        self.assertEqual(record["observed"]["mca_changes"]["untracked"], ["crew-was-here.txt"])
        self.assertIn("+hello", Path(record["files"]["patch"]).read_text())
        self.assertFalse((self.repo / "crew-was-here.txt").exists())
        code, again = self.relay("run", "--mode", "implement", "--worktree", "fix-typo", "--brief", "-")
        self.assertEqual(code, 2, again)
        self.assertIn("--resume RUN_ID", again["error"])
        self.assertIn("--reuse-worktree RUN_ID", again["error"])

    def test_requests_that_break_the_contract_are_refused_before_mca_runs(self):
        cases = [
            ["--mode", "implement"],
            ["--mode", "review", "--worktree", "x"],
            ["--mode", "review", "--allow", "*"],
            ["--mode", "review", "--allow", "WebFetch"],
            ["--mode", "review", "--model", "glm; rm -rf ~"],
            ["--mode", "review", "--fork"],
            ["--mode", "review", "--provider", "nope"],
            ["--mode", "review", "--effort", "ultra"],
            ["--mode", "review", "--compact-at", "99"],
            ["--mode", "review", "--max-duration", "10m", "--timeout", "300"],
        ]
        for args in cases:
            with self.subTest(args=args):
                code, record = self.relay("run", "--brief", "-", *args)
                self.assertEqual(code, 2, record)
                self.assertEqual(record["status"], "usage_error", args)
        self.assertEqual(self.runs(), [])

    def test_resume_continues_the_session_and_keeps_its_model(self):
        first = self.review("--model", "glm-flash", "--effort", "low")
        code, second = self.relay("run", "--resume", first["run_id"], "--brief", "-", brief="Now check docs/ too.")
        self.assertEqual(code, 0, second)
        argv = self.last_argv()
        self.assertEqual(self.flag(argv, "-r"), first["mca"]["session_id"])
        for absent in ("--session-id", "--model", "--provider", "--effort", "--fork", "--title"):
            self.assertNotIn(absent, argv)
        self.assertEqual(second["mca"]["session_id"], first["mca"]["session_id"])
        self.assertEqual(second["request"]["resume_from"]["run_id"], first["run_id"])
        _, third = self.relay("run", "--resume", first["mca"]["session_id"], "--brief", "-", brief="Summarize.")
        self.assertEqual(third["request"]["resume_from"]["run_id"], second["run_id"])
        # mca keeps the session's model and effort on -r: changing them needs a fresh session or --fork.
        for args in (["--model", "deepseek-flash"], ["--provider", "deepseek"], ["--effort", "high"]):
            code, refused = self.relay("run", "--resume", first["run_id"], *args, "--brief", "-")
            self.assertEqual(code, 2, refused)
            self.assertIn("--fork", refused["error"])
        code, same = self.relay("run", "--resume", first["run_id"], "--model", "openrouter/glm-flash", "--brief", "-")
        self.assertEqual(code, 0, same)

    def test_fork_switches_model_under_a_new_session(self):
        first = self.review()
        code, forked = self.relay("run", "--resume", first["run_id"], "--fork", "--model", "deepseek-flash",
                                  "--effort", "high", "--brief", "-", brief="Try another angle.")
        self.assertEqual(code, 0, forked)
        argv = self.last_argv()
        self.assertEqual(self.flag(argv, "-r"), first["mca"]["session_id"])
        self.assertIn("--fork", argv)
        self.assertNotIn("--session-id", argv)
        self.assertEqual(self.flag(argv, "--model"), "deepseek-flash")
        self.assertEqual(self.flag(argv, "--effort"), "high")
        self.assertNotEqual(forked["mca"]["session_id"], first["mca"]["session_id"])

    def test_failed_results_are_errors(self):
        for scenario, needle in (("provider_error", "429"), ("session_busy", "session_busy"),
                                 ("structured_failed", "structured_output"), ("garbage", "no JSON result")):
            with self.subTest(scenario=scenario):
                code, record = self.relay("run", "--mode", "review", "--brief", "-", FAKE_MCA_SCENARIO=scenario)
                self.assertEqual(code, 1)
                self.assertEqual(record["status"], "error")
                self.assertIn(needle, record["error"])

    def test_budget_stop_with_a_valid_report_completes_with_a_note(self):
        record = self.review(FAKE_MCA_SCENARIO="budget_stop")
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["mca"]["stop_reason"], "max_turns")
        self.assertTrue(any("max_turns" in note for note in record["notes"]))

    def test_timeout_sends_sigterm_and_keeps_mcas_result(self):
        started = time.monotonic()
        code, record = self.relay("run", "--mode", "review", "--timeout", "2", "--brief", "-",
                                  FAKE_MCA_SCENARIO="term_result")
        self.assertEqual(code, 1)
        self.assertEqual(record["status"], "timed_out")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(record["mca"]["exit_code"], 143)
        self.assertEqual(record["mca"]["stop_reason"], "interrupted")
        self.assertTrue(record["mca"]["kept_incomplete"])
        self.assertTrue(record["mca"]["session_id"])

    def test_missing_mca(self):
        code, record = self.relay("run", "--mode", "review", "--brief", "-", MCA_CREW_BIN=str(self.tmp / "nope"))
        self.assertEqual(code, 127)
        self.assertEqual(record["status"], "mca_unavailable")

    def test_verification_is_recorded_apart_from_the_claim(self):
        record = self.review()
        code, verified = self.relay("verify", record["run_id"], "--verdict", "rejected",
                                    "--check", "failed=pytest -q", "--note", "Finding 1 is wrong.")
        self.assertEqual(code, 0, verified)
        self.assertEqual(verified["verification"]["verdict"], "rejected")
        self.assertEqual(verified["verification"]["checks"], [{"command": "pytest -q", "status": "failed"}])
        self.assertEqual(verified["claimed"]["status"], "complete")

    def test_background_run_can_be_polled_and_listed(self):
        code, record = self.relay("run", "--mode", "review", "--background", "--brief", "-")
        self.assertEqual(code, 0, record)
        self.assertIn(record["status"], ("queued", "running"))
        _, done = self.relay("status", record["run_id"], "--wait", "60")
        self.assertEqual(done["status"], "completed", done)
        _, runs = self.relay("list")
        self.assertEqual(runs[0]["run_id"], record["run_id"])
        self.assertEqual(runs[0]["session_id"], done["mca"]["session_id"])
        self.assertEqual(runs[0]["cost"]["currency"], "USD")


if __name__ == "__main__":
    unittest.main()
