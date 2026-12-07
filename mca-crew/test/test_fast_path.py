"""The calling agent's fast path: loose model names, scout as the default mode, one-call runs, short output."""

import json
import unittest
from pathlib import Path

from test_runner import RelayHarness


class FastPathTests(RelayHarness):
    def short(self, *args, **env):
        """Run the relay with its default short view (the harness asks for full records otherwise)."""
        return self.relay(*args, MCA_CREW_OUTPUT="", **env)

    def test_loose_model_names_resolve_to_configured_models(self):
        cases = [((), "deepseek", "deepseek", "deepseek-chat"),       # a provider's id: its default model
                 ((), "glm", "openrouter", "glm-flash"),              # an alias on the default provider
                 (("--provider", "openrouter"), "deepseek", "openrouter", "deepseek-flash")]
        for extra, word, provider, alias in cases:
            record = self.review(*extra, "--model", word)
            self.assertEqual((record["request"]["provider"], record["request"]["model"]), (provider, alias), word)
            self.assertEqual(self.flag(self.last_argv(), "--model"), alias)
            self.assertTrue(any(f"resolved to {provider}/{alias}" in note for note in record["notes"]))

    def test_unknown_names_and_full_ids_pass_through(self):
        record = self.review("--model", "vendor/some-model-7b")
        self.assertEqual(record["request"]["model"], "vendor/some-model-7b")
        record = self.review("--model", "nothing-like-it")
        self.assertTrue(any("raw model id" in note for note in record["notes"]))

    def test_scout_is_the_default_and_read_only(self):
        code, record = self.relay("run", "--brief", "-", brief="Where is the greeting defined?")
        self.assertEqual(code, 0, record)
        self.assertEqual(record["mode"], "scout")
        self.assertEqual(self.flag(self.last_argv(), "--mode"), "plan")
        self.assertIn("write", self.flag(self.last_argv(), "--disallowed-tools"))
        self.assertIn("Mode: scout", Path(record["files"]["worker_prompt"]).read_text())
        self.assertIs(record["observed"]["read_only_violation"], False)

    def test_a_worktree_name_implies_implement(self):
        code, record = self.relay("run", "--worktree", "fix", "--brief", "-", brief="Fix it.")
        self.assertEqual(code, 0, record)
        self.assertEqual(record["mode"], "implement")

    def test_the_short_view_holds_what_the_caller_acts_on(self):
        ledger = {"commands": [{"command": "pytest -q", "exit_code": 1, "timed_out": False, "ok": True}],
                  "reads": [], "searches": [], "writes": [], "web": [], "dropped": {}}
        code, view = self.short("run", "--mode", "review", "--brief", "-", FAKE_MCA_ACTIVITY=json.dumps(ledger))
        self.assertEqual(code, 0, view)
        self.assertEqual(view["status"], "completed")
        self.assertIn("summary", view["claimed"])
        self.assertTrue(view["model"].startswith("openrouter/"))
        self.assertTrue(any("ledger says contradicted" in flag for flag in view["flags"]), view["flags"])
        self.assertTrue(Path(view["record"], "run.json").is_file())
        for heavy in ("request", "host", "evidence", "worker", "files", "observed"):
            self.assertNotIn(heavy, view)
        code, full = self.short("status", view["run_id"], "--full")
        self.assertIn("request", full)

    def test_a_change_mca_never_wrote_is_not_blamed_on_mca(self):
        code, view = self.short("run", "--mode", "review", "--brief", "-", FAKE_MCA_SCENARIO="edit")
        self.assertTrue(any("records no writes by mca" in flag for flag in view["flags"]), view["flags"])
        ledger = {"commands": [], "reads": [], "searches": [], "web": [], "dropped": {},
                  "writes": [{"path": "crew-was-here.txt"}]}
        (self.repo / "crew-was-here.txt").unlink()
        code, view = self.short("run", "--mode", "review", "--brief", "-", FAKE_MCA_SCENARIO="edit",
                                FAKE_MCA_ACTIVITY=json.dumps(ledger))
        self.assertTrue(any(flag.startswith("READ-ONLY VIOLATION") for flag in view["flags"]), view["flags"])

    def test_open_ended_interpreter_allows_are_refused(self):
        for pattern in ("python3 *", "bash *", "/usr/bin/env *", "npx *"):
            code, out = self.relay("run", "--allow", pattern, "--brief", "-")
            self.assertEqual(code, 2, pattern)
            self.assertIn("any code", out["error"])
        self.review("--allow", "python3 -m unittest *", "--allow", "npx jest *")

    def test_full_output_of_several_runs_keeps_the_baseline_out(self):
        first = self.review()["run_id"]
        second = self.review()["run_id"]
        code, records = self.relay("status", first, second)
        self.assertEqual(len(records), 2)
        self.assertFalse(any("baseline" in r for r in records))

    def test_costs_print_plainly(self):
        from mca_crew_lib.digest import _cost
        cases = {1234.5: "1234.5 USD", 0.0123: "0.0123 USD", 0.00001234: "1.2e-05 USD", 0: "0 USD"}
        for run, text in cases.items():
            self.assertEqual(_cost({"mca": {"cost": {"run": run, "currency": "USD"}}}), text)

    def test_run_wait_starts_and_waits_in_one_call(self):
        code, view = self.short("run", "--wait", "60", "--brief", "-")
        self.assertEqual(code, 0, view)
        self.assertEqual(view["status"], "completed")
        self.assertTrue(json.loads(Path(view["record"], "run.json").read_text())["request"]["background"])

    def test_status_waits_on_several_runs(self):
        first = self.short("run", "--background", "--brief", "-")[1]["run_id"]
        second = self.short("run", "--background", "--model", "deepseek", "--brief", "-")[1]["run_id"]
        code, views = self.short("status", first, second, "--wait", "60")
        self.assertEqual(code, 0, views)
        self.assertEqual([v["status"] for v in views], ["completed", "completed"])
        self.assertTrue(views[1]["model"].startswith("deepseek/"))


if __name__ == "__main__":
    unittest.main()
