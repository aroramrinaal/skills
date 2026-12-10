"""The report's claims checked against mca's activity ledger (`--include-activity`)."""

import json
import unittest
from pathlib import Path

from test_runner import RelayHarness  # puts the skill's scripts folder on sys.path

from mca_crew_lib.evidence import compare, compare_checks, compare_citations  # noqa: E402


def run(command, exit_code=0, **extra):
    return {"command": command, "exit_code": exit_code, "timed_out": False, "timeout_s": 60, "ok": True, **extra}


def report(checks=(), findings=()):
    return {"status": "complete", "summary": "", "findings": list(findings), "changed_files": [],
            "checks": list(checks), "open_issues": []}


class CheckComparisonTests(unittest.TestCase):
    def verdicts(self, checks, commands, dropped=0):
        return [(c["command"], c["observed"], c["verdict"]) for c in compare_checks(checks, commands, dropped)]

    def test_claimed_results_against_real_exit_codes(self):
        checks = [{"command": "pytest -q", "status": "passed"},
                  {"command": "npm test", "status": "passed"},
                  {"command": "ruff check .", "status": "passed"},
                  {"command": "make lint", "status": "failed"},
                  {"command": "cargo test", "status": "denied"}]
        commands = [run("pytest -q"), run("npm test", 1), run("make lint", 2)]
        self.assertEqual(self.verdicts(checks, commands), [
            ("pytest -q", "passed", "consistent"),
            ("npm test", "failed", "contradicted"),
            ("ruff check .", "not_run", "never_ran"),
            ("make lint", "failed", "consistent"),
        ])

    def test_the_last_run_of_a_command_counts(self):
        commands = [run("pytest -q", 1), run("pytest -q", 0)]
        [entry] = compare_checks([{"command": "pytest -q", "status": "passed"}], commands)
        self.assertEqual((entry["verdict"], entry["runs"]), ("consistent", 2))

    def test_timeouts_and_errors_contradict_a_pass(self):
        commands = [run("pytest -q", None, timed_out=True), run("npm test", None, ok=False)]
        checks = [{"command": "pytest -q", "status": "passed"}, {"command": "npm test", "status": "passed"}]
        self.assertEqual([c["observed"] for c in compare_checks(checks, commands)], ["timed_out", "error"])

    def test_loose_matching_follows_tokens_not_substrings(self):
        commands = [run("cd app && pytest -q tests/ 2>&1"), run("ls")]
        [entry] = compare_checks([{"command": "pytest -q", "status": "passed"}], commands)
        self.assertEqual(entry["verdict"], "consistent")
        self.assertEqual(entry["ran_as"], "cd app && pytest -q tests/ 2>&1")
        [entry] = compare_checks([{"command": "pytest tests/ls_test.py", "status": "passed"}], [run("ls")])
        self.assertEqual(entry["verdict"], "never_ran")
        self.assertEqual(compare_checks([{"command": "  ", "status": "passed"}], [run("ls")])[0]["verdict"], "never_ran")

    def test_dropped_commands_make_a_missing_run_unknown(self):
        [entry] = compare_checks([{"command": "pytest -q", "status": "passed"}], [], dropped=3)
        self.assertEqual(entry["verdict"], "unknown")


class CitationTests(unittest.TestCase):
    def test_cited_lines_against_lines_read(self):
        findings = [{"severity": "high", "title": "a", "detail": "", "file": "src/a.py", "line": 12},
                    {"severity": "low", "title": "b", "detail": "", "file": "./src/a.py", "line": 300},
                    {"severity": "low", "title": "c", "detail": "", "file": "/repo/src/b.py", "line": 3},
                    {"severity": "info", "title": "no line", "detail": "", "file": "src/a.py"}]
        reads = [{"path": "src/a.py", "lines": [[1, 50], [100, 120]]}]
        seen = [c["seen"] for c in compare_citations(findings, reads, "/repo")]
        self.assertEqual(seen, ["read", "line_not_read", "file_not_read"])
        self.assertEqual(compare_citations(findings[2:3], [], "/repo", dropped=2)[0]["seen"], "unknown")

    def test_a_file_mca_wrote_counts_as_seen(self):
        findings = [{"severity": "info", "title": "new", "detail": "", "file": "test_calc.py", "line": 1}]
        [entry] = compare_citations(findings, [], "/repo", writes=[{"path": "/repo/test_calc.py"}])
        self.assertEqual(entry["seen"], "written")

    def test_absolute_ledger_paths_inside_the_workspace_match(self):
        reads = [{"path": "/repo/src/a.py", "lines": [[1, 20]]}]
        findings = [{"severity": "high", "title": "a", "detail": "", "file": "src/a.py", "line": 5}]
        self.assertEqual(compare_citations(findings, reads, "/repo")[0]["seen"], "read")


class CompareTests(unittest.TestCase):
    def test_counts_and_notes(self):
        activity = {"commands": [run("pytest -q", 1), run("ls")], "reads": [{"path": "a.py", "lines": [[1, 5]]}],
                    "searches": [{"pattern": "x"}], "writes": [], "web": [], "dropped": {"commands": 0, "reads": 0}}
        claimed = report([{"command": "pytest -q", "status": "passed"}],
                         [{"severity": "high", "title": "t", "detail": "", "file": "a.py", "line": 9}])
        evidence, notes = compare(claimed, activity, "/repo")
        self.assertTrue(evidence["available"])
        self.assertEqual(evidence["counts"]["contradicted"], 1)
        self.assertEqual(evidence["counts"]["unread_citations"], 1)
        self.assertEqual(evidence["counts"]["commands_failed"], 1)
        self.assertEqual(len(notes), 2)
        evidence, notes = compare(None, activity, "/repo")  # no valid report: nothing to compare
        self.assertEqual((evidence["checks"], notes), ([], []))


class RelayEvidenceTests(RelayHarness):
    def test_runs_ask_for_the_ledger_and_record_evidence(self):
        record = self.review()
        self.assertIn("--include-activity", self.last_argv())
        self.assertEqual([c["verdict"] for c in record["evidence"]["checks"]], ["consistent"])
        self.assertEqual(json.loads(Path(record["files"]["activity"]).read_text())["commands"][0]["command"], "pytest -q")
        self.assertFalse(any("ledger" in note for note in record["notes"]))

    def test_a_contradicted_check_is_flagged_without_changing_the_status(self):
        ledger = {"commands": [{"command": "pytest -q", "exit_code": 1, "timed_out": False, "ok": True}],
                  "reads": [], "searches": [], "writes": [], "web": [], "dropped": {}}
        record = self.review(FAKE_MCA_ACTIVITY=json.dumps(ledger))
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["claimed"]["checks"][0]["status"], "passed")
        self.assertEqual(record["evidence"]["checks"][0]["verdict"], "contradicted")
        self.assertTrue(any("disagrees" in note for note in record["notes"]))

    def follow_up(self, *args, reads=(), writes=(), **env):
        """A run whose report cites src/a.py:12 and claims `pytest -q` passed; returns (record, seen)."""
        ledger = {"commands": [], "reads": list(reads), "searches": [], "writes": list(writes), "web": [], "dropped": {}}
        findings = [{"severity": "info", "title": "a", "detail": "", "file": "src/a.py", "line": 12}]
        code, record = self.relay("run", *args, "--brief", "-", FAKE_MCA_ACTIVITY=json.dumps(ledger),
                                  FAKE_MCA_FINDINGS=json.dumps(findings), **env)
        self.assertEqual(code, 0, record)
        return record, record["evidence"]["citations"][0]["seen"]

    READ = [{"path": "src/a.py", "lines": [[1, 50]]}]

    def test_a_follow_up_may_cite_what_earlier_runs_of_its_chat_read(self):
        first, seen = self.follow_up("--mode", "review", reads=self.READ)
        self.assertEqual(seen, "read")
        second, seen = self.follow_up("--resume", first["run_id"])
        self.assertEqual(seen, "read")
        third, seen = self.follow_up("--resume", second["run_id"])
        self.assertEqual(seen, "read")
        self.assertFalse(any("never read" in note for note in third["notes"]))
        # Counts and claimed checks stay this run's own.
        self.assertEqual(third["evidence"]["counts"]["files_read"], 0)
        self.assertEqual(third["evidence"]["checks"][0]["verdict"], "never_ran")

    def test_the_whole_session_counts_whichever_of_its_runs_is_resumed(self):
        first, seen = self.follow_up("--mode", "review")
        self.assertEqual(seen, "file_not_read")
        self.follow_up("--resume", first["run_id"], reads=self.READ)
        self.assertEqual(self.follow_up("--resume", first["run_id"])[1], "read")

    def test_a_fork_knows_its_source_up_to_the_fork_and_not_after(self):
        first, _ = self.follow_up("--mode", "review")
        fork, seen = self.follow_up("--resume", first["run_id"], "--fork")
        self.assertEqual(seen, "file_not_read")
        self.follow_up("--resume", first["run_id"], reads=self.READ)  # the source goes on without the fork
        self.assertEqual(self.follow_up("--resume", fork["run_id"])[1], "file_not_read")
        late, seen = self.follow_up("--resume", first["run_id"], "--fork")
        self.assertEqual(seen, "read")
        self.assertEqual(self.follow_up("--resume", late["run_id"])[1], "read")

    def test_another_chat_does_not_count(self):
        self.follow_up("--mode", "review", reads=self.READ)
        self.assertEqual(self.follow_up("--mode", "review")[1], "file_not_read")

    def test_an_earlier_run_without_a_ledger_leaves_it_unknown(self):
        first, _ = self.follow_up("--mode", "review", reads=self.READ)
        Path(first["files"]["activity"]).unlink()
        self.assertEqual(self.follow_up("--resume", first["run_id"])[1], "unknown")
        other_lines = [{"path": "src/a.py", "lines": [[40, 50]]}]
        self.assertEqual(self.follow_up("--resume", first["run_id"], reads=other_lines)[1], "unknown")

    def test_an_mca_without_the_ledger_still_runs(self):
        features = "bare,bash-allow,bash-deny,compact-at,include-patch,json,json-schema,keep-incomplete,plan-bash,scrub-env,session-id,title"
        record = self.review(FAKE_MCA_FEATURES=features)
        self.assertNotIn("--include-activity", self.last_argv())
        self.assertIsNone(record["evidence"])
        code, report_ = self.relay("preflight", FAKE_MCA_FEATURES=features)
        self.assertEqual(code, 0)
        self.assertTrue(any("activity ledger" in note for note in report_["notes"]))
