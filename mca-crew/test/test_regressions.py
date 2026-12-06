"""Failure-oriented relay tests: permissions, the read-only tripwire, process ownership and recovery.

All workers are local fakes; no model calls.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from test_runner import RELAY, RelayHarness

from mca_crew_lib import execution, gitops, policy, processes, results


class RegressionTests(RelayHarness):
    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = condition()
            if result:
                return result
            time.sleep(.05)
        self.fail("condition did not become true within 10s")

    def background(self, mode="review", **env):
        args = ["run", "--mode", mode, "--background", "--brief", "-"]
        if mode == "implement":
            args += ["--worktree", "busy"]
        code, record = self.relay(*args, FAKE_MCA_SCENARIO="sleep", **env)
        self.assertEqual(code, 0, record)
        self.addCleanup(self.stop_test_run, record)
        self.wait_for(lambda: self.log.exists() and self.log.stat().st_size)
        return record

    def stop_test_run(self, record):
        # Even a failing assertion must not leave a fake process behind.
        path = Path(record["files"]["run_dir"]) / "run.json"
        if path.exists():
            record = json.loads(path.read_text())
            for identity in (record.get("child"), record.get("worker")):
                if identity and processes.same_process(identity):
                    try:
                        os.killpg(identity["pid"], signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_old_mca_is_rejected_before_creating_worktree(self):
        code, result = self.relay("run", "--mode", "implement", "--worktree", "unsupported", "--brief", "-",
                                  FAKE_MCA_FEATURES="json,json-schema,bare")
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "mca_incompatible")
        self.assertEqual(self.runs(), [])
        self.assertNotIn("crew/unsupported", self.git("branch", "--list"))

    def test_wildcards_and_rule_injection_are_rejected(self):
        for rule in ("*", "* foo", " * ", "Bash(*)", "Bash( )", "", "$(rm) *", "pytest\nrm -rf ~", "WebSearch"):
            with self.subTest(rule=rule):
                code, _ = self.relay("run", "--mode", "review", "--allow", rule, "--brief", "-")
                self.assertEqual(code, 2)
        self.assertEqual(self.runs(), [])

    def test_specific_rules_work_and_claude_style_rules_unwrap(self):
        rules = ["pytest *", "Bash(npm test *)", "/usr/bin/git status", "python3 -m unittest *"]
        args = [part for rule in rules for part in ("--allow", rule)]
        record = self.review(*args)
        allowed = self.flags(self.last_argv(), "--bash-allow")
        for expected in ("pytest *", "npm test *", "/usr/bin/git status", "python3 -m unittest *"):
            self.assertIn(expected, allowed)
        self.assertIn("npm test *", record["request"]["allow"])

    def test_built_in_denials_cannot_be_cleared_or_outranked(self):
        self.review("--allow", "git *", "--deny", "make deploy *", "--clear-deny")
        denied = self.flags(self.last_argv(), "--bash-deny")
        for rule in policy.BUILT_IN_DENY:
            self.assertIn(rule, denied)
        self.assertIn("git *", self.flags(self.last_argv(), "--bash-allow"))
        # --clear-deny drops inherited extra denials, not ones given in the same command.
        self.assertIn("make deploy *", denied)

    def test_extra_denials_are_added_and_inherited(self):
        first = self.review("--deny", "make deploy *")
        self.assertIn("make deploy *", self.flags(self.last_argv(), "--bash-deny"))
        self.relay("run", "--resume", first["run_id"], "--brief", "-")
        self.assertIn("make deploy *", self.flags(self.last_argv(), "--bash-deny"))
        _, third = self.relay("run", "--resume", first["run_id"], "--clear-deny", "--brief", "-")
        self.assertNotIn("make deploy *", self.flags(self.last_argv(), "--bash-deny"))
        self.assertIn("git push *", self.flags(self.last_argv(), "--bash-deny"))
        self.assertEqual(third["request"]["deny"], [])

    def test_clean_commit_is_detected_in_review(self):
        before = self.git("rev-parse", "HEAD").strip()
        record = self.review(FAKE_MCA_SCENARIO="commit")
        observed = record["observed"]
        self.assertTrue(observed["read_only_violation"])
        self.assertTrue(observed["head_changed"])
        self.assertEqual(observed["head_before"], before)
        self.assertNotEqual(observed["head_after"], before)
        self.assertEqual(observed["changed_files"], ["README.md"])
        self.assertEqual(len(observed["commits"]), 1)

    def test_already_dirty_content_change_is_named(self):
        (self.repo / "README.md").write_text("dirty before\n")
        record = self.review(FAKE_MCA_SCENARIO="tracked_edit")
        self.assertTrue(record["observed"]["read_only_violation"])
        self.assertEqual(record["observed"]["changed_files"], ["README.md"])

    def test_index_changes_and_preserved_mtime_untracked_edits_are_seen(self):
        target = self.repo / "extra.txt"
        target.write_text("before")
        before = gitops.fingerprint(self.repo)
        old_stat = target.stat()
        target.write_text("after!")
        os.utime(target, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        record = {"mode": "review", "observed": {}}
        results.observe(record, self.repo, before)
        self.assertTrue(record["observed"]["read_only_violation"])
        self.assertIn("extra.txt", record["observed"]["changed_files"])
        (self.repo / "README.md").write_text("stage me\n")
        before = gitops.fingerprint(self.repo)
        self.git("add", "README.md")
        results.observe(record, self.repo, before)
        self.assertIn("README.md", record["observed"]["changed_files"])

    def test_unreadable_fingerprint_cannot_report_unchanged(self):
        with patch.object(Path, "open", side_effect=PermissionError("unreadable")):
            before = gitops.fingerprint(self.repo)
            record = {"mode": "review", "observed": {}}
            results.observe(record, self.repo, before)
        self.assertFalse(record["observed"]["coverage_complete"])
        self.assertIsNone(record["observed"]["read_only_violation"])

    def test_resume_inherits_limits_and_rules_with_explicit_overrides(self):
        first = self.review("--model", "glm-flash", "--effort", "low", "--max-turns", "7", "--timeout", "600",
                            "--max-cost", "0.5", "--allow", "pytest *", "--sandbox", "--no-scrub-env", "--web")
        _, second = self.relay("run", "--resume", first["run_id"], "--brief", "-")
        for key in ("model", "effort", "max_turns", "timeout_s", "max_cost", "allow", "sandbox", "scrub_env", "web"):
            self.assertEqual(first["request"][key], second["request"][key], key)
        self.assertEqual(second["request"]["overrides"], {})
        argv = self.last_argv()
        self.assertEqual(self.flag(argv, "--max-cost"), "0.5")
        self.assertEqual(self.flag(argv, "--max-turns"), "7")
        self.assertIn("--sandbox", argv)
        self.assertNotIn("--scrub-env", argv)
        self.assertIn("web_search", self.flag(argv, "--tools"))
        _, third = self.relay("run", "--resume", second["run_id"], "--max-turns", "9", "--allow", "npm test *",
                              "--brief", "-")
        self.assertEqual(third["request"]["max_turns"], 9)
        self.assertEqual(third["request"]["allow"], ["pytest *", "npm test *"])
        _, fourth = self.relay("run", "--resume", third["run_id"], "--clear-allow", "--no-web", "--brief", "-")
        self.assertEqual(fourth["request"]["allow"], [])
        self.assertNotIn("web_search", self.flag(self.last_argv(), "--tools"))

    def test_active_implementation_rejects_resume_fork_and_shared_review(self):
        first = self.background(mode="implement")
        for flags in ([], ["--fork"]):
            code, result = self.relay("run", "--resume", first["run_id"], *flags, "--brief", "-")
            self.assertEqual(code, 2, result)
        code, _ = self.relay("run", "--mode", "review", "--cwd", first["cwd"], "--brief", "-")
        self.assertEqual(code, 2)
        code, other = self.relay("run", "--mode", "implement", "--worktree", "independent", "--brief", "-")
        self.assertEqual(code, 0, other)
        self.assertNotEqual(first["cwd"], other["cwd"])
        code, stopped = self.relay("cancel", first["run_id"])
        self.assertEqual(code, 0, stopped)
        self.assertEqual(stopped["status"], "interrupted")
        code, resumed = self.relay("run", "--resume", first["run_id"], "--fork", "--brief", "-")
        self.assertEqual(code, 0, resumed)

    def test_two_simultaneous_resumes_only_one_can_reserve_session(self):
        first = self.review()
        procs = [subprocess.Popen([sys.executable, str(RELAY), "run", "--resume", first["run_id"],
                                   "--background", "--brief", "-"], cwd=self.repo,
                                  env=dict(self.env, FAKE_MCA_SCENARIO="sleep"),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(2)]
        for proc in procs:
            proc.stdin.write("Continue reviewing.")
            proc.stdin.close()
            proc.stdin = None
        outcomes = [(proc, json.loads(proc.communicate(timeout=20)[0])) for proc in procs]
        for proc, result in outcomes:
            if proc.returncode == 0:
                self.addCleanup(self.stop_test_run, result)
        self.assertEqual(sorted(proc.returncode for proc in procs), [0, 2])
        for proc, result in outcomes:
            if proc.returncode == 0:
                self.relay("cancel", result["run_id"])

    def test_descendant_stops_even_when_it_ignores_sigterm(self):
        record = self.review(FAKE_MCA_SCENARIO="descendant")
        self.assertFalse(processes.group_members(record["child"]["pid"]))
        self.assertIsNotNone(record["finished_at"])

    def test_worker_crash_reaps_live_mca_before_releasing_reservation(self):
        first = self.background(mode="implement")
        os.kill(first["worker_pid"], signal.SIGKILL)
        self.wait_for(lambda: not processes.same_process(first["worker"]))
        _, record = self.relay("status", first["run_id"])
        self.assertEqual(record["status"], "error", record)
        self.assertFalse(processes.group_members(record["child"]["pid"]))
        self.assertIn("execution has stopped", record["error"])
        code, _ = self.relay("run", "--resume", first["run_id"], "--brief", "-")
        self.assertEqual(code, 0)

    def test_unidentifiable_group_stays_reserved(self):
        first = self.background(mode="implement")
        os.kill(first["worker_pid"], signal.SIGKILL)
        self.wait_for(lambda: not processes.same_process(first["worker"]))
        with patch.dict(os.environ, self.env):
            with patch.object(execution, "stop_group", return_value=False):
                result = execution.refresh(first)
        self.assertEqual(result["status"], "orphaned")
        self.assertIsNone(result["finished_at"])
        code, _ = self.relay("run", "--resume", first["run_id"], "--brief", "-")
        self.assertEqual(code, 2)
        self.relay("status", first["run_id"])  # real cleanup

    def test_reused_process_identity_is_never_signalled(self):
        current = processes.process_identity(os.getpid())
        wrong = dict(current, started="not this process")
        with patch.object(processes, "group_members", return_value={os.getpid(): current}):
            with patch.object(processes.os, "killpg") as kill:
                self.assertFalse(processes.stop_group(wrong))
                kill.assert_not_called()

    def test_cancel_sends_sigterm_first_so_mca_saves_the_session(self):
        first = self.background()
        sent = []
        real = os.killpg
        with patch.object(processes.os, "killpg", side_effect=lambda pgid, sig: (sent.append(sig), real(pgid, sig))):
            processes.stop_group(json.loads(Path(first["files"]["run_dir"], "run.json").read_text())["child"],
                                 owned=True)
        self.assertEqual(sent[0], signal.SIGTERM)

    def test_gated_child_without_release_never_invokes_mca(self):
        finished = self.review()
        calls = len(self.runs())
        proc = subprocess.run([sys.executable, str(RELAY), "_exec", finished["run_id"]],
                              input="", capture_output=True, text=True, env=self.env, timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(len(self.runs()), calls)

    def test_success_without_valid_report_is_a_report_failure(self):
        for scenario in ("missing_report", "invalid_report", "invalid_nested_report"):
            with self.subTest(scenario=scenario):
                code, record = self.relay("run", "--mode", "review", "--brief", "-", FAKE_MCA_SCENARIO=scenario)
                self.assertEqual(code, 1)
                self.assertEqual(record["status"], "error")
                self.assertEqual(record["mca"]["exit_code"], 0)
                self.assertIsNone(record["claimed"])
                self.assertIsNotNone(record["report_error"])
                self.assertIn("structured report", record["error"])

    def test_nonfinite_cost_is_rejected(self):
        for amount in ("nan", "inf", "-1", "0"):
            code, _ = self.relay("run", "--mode", "review", "--max-cost=" + amount, "--brief", "-")
            self.assertEqual(code, 2)
