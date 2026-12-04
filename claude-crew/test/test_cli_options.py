"""Claude Code CLI options the relay adds beyond the basic profile (checked against a fake claude)."""

import json

from test_runner import RelayHarness


class CliOptionTests(RelayHarness):
    def run_review(self, *args, **env):
        code, record = self.relay("run", "--mode", "review", *args, "--brief", "-", **env)
        self.assertEqual(code, 0, record)
        return record

    def denied(self, argv):
        return self.flag(argv, "--disallowedTools").split(",")

    def test_git_state_changes_and_dash_c_bypasses_are_denied(self):
        self.run_review("--allow", "Bash(git *)")
        denied = self.denied(self.calls()[0]["argv"])
        for rule in ("Bash(git commit *)", "Bash(git push *)", "Bash(git reset *)", "Bash(git checkout *)",
                     "Bash(git -C *)", "Bash(git -c *)", "mcp__*"):
            self.assertIn(rule, denied)
        # Read-only git still works: none of the allowed read rules is denied.
        argv = self.calls()[0]["argv"]
        self.assertIn("Bash(git diff *)", argv)
        self.assertNotIn("Bash(git diff *)", denied)

    def test_sandbox_is_opt_in_inherited_and_can_be_switched_off(self):
        first = self.run_review()
        self.assertNotIn("--settings", self.calls()[0]["argv"])
        self.assertIs(first["request"]["sandbox"], False)
        second = self.run_review("--sandbox")
        settings = json.loads(self.flag(self.calls()[1]["argv"], "--settings"))
        self.assertEqual(settings, {"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": False,
                                                "allowUnsandboxedCommands": False, "failIfUnavailable": True}})
        code, resumed = self.relay("run", "--resume", second["run_id"], "--brief", "-")
        self.assertEqual(code, 0, resumed)
        self.assertIn("--settings", self.calls()[2]["argv"])
        self.assertEqual(resumed["request"]["overrides"], {})
        code, off = self.relay("run", "--resume", resumed["run_id"], "--no-sandbox", "--brief", "-")
        self.assertEqual(code, 0, off)
        self.assertNotIn("--settings", self.calls()[3]["argv"])
        self.assertEqual(off["request"]["overrides"], {"sandbox": False})

    def test_fallback_models_are_passed_and_validated(self):
        record = self.run_review("--model", "opus", "--fallback-model", "sonnet,haiku")
        self.assertEqual(self.flag(self.calls()[0]["argv"], "--fallback-model"), "sonnet,haiku")
        self.assertEqual(record["request"]["fallback_model"], "sonnet,haiku")
        code, result = self.relay("run", "--mode", "review", "--fallback-model", "sonnet,; rm", "--brief", "-")
        self.assertEqual(code, 2, result)

    def test_sessions_get_a_findable_display_name(self):
        record = self.run_review()
        self.assertEqual(self.flag(self.calls()[0]["argv"], "--name"), f"claude-crew review {record['run_id']}")

    def test_result_details_are_recorded(self):
        record = self.run_review()
        claude = record["claude"]
        self.assertEqual(claude["stop_reason"], "end_turn")
        self.assertEqual(claude["terminal_reason"], "completed")
        self.assertEqual(claude["duration_api_ms"], 900)
        self.assertEqual(claude["usage"], {"input_tokens": 10, "output_tokens": 20})
        self.assertEqual(claude["model_costs_usd"], {"claude-sonnet-5-5": 0.12})

    def test_api_error_status_is_named_in_the_error(self):
        code, record = self.relay("run", "--mode", "review", "--brief", "-", FAKE_CLAUDE_SCENARIO="error")
        self.assertEqual(code, 1)
        self.assertEqual(record["claude"]["api_error_status"], 529)
        self.assertIn("API status 529", record["error"])

    def test_worker_is_not_marked_as_nested_and_background_wait_is_capped(self):
        self.run_review(CLAUDECODE="1")
        env = self.calls()[0]["env"]
        self.assertIsNone(env["CLAUDECODE"])
        self.assertEqual(env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"], "60000")
        self.run_review(CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="5000")
        self.assertEqual(self.calls()[1]["env"]["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"], "5000")

    def test_commands_claude_runs_get_a_scrubbed_environment_by_default(self):
        first = self.run_review()
        self.assertIs(first["request"]["scrub_env"], True)
        self.assertEqual(self.calls()[0]["env"]["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"], "1")
        code, resumed = self.relay("run", "--resume", first["run_id"], "--no-scrub-env", "--brief", "-")
        self.assertEqual(code, 0, resumed)
        self.assertIsNone(self.calls()[1]["env"]["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"])
        self.assertEqual(resumed["request"]["overrides"], {"scrub_env": False})
        code, again = self.relay("run", "--resume", resumed["run_id"], "--brief", "-")
        self.assertEqual(code, 0, again)
        self.assertIsNone(self.calls()[2]["env"]["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"])  # inherited

    def test_host_control_tokens_never_reach_claude(self):
        record = self.run_review(ANTIGRAVITY_CONVERSATION_ID="conv-1", ANTIGRAVITY_CSRF_TOKEN="csrf-not-real",
                                 ANTIGRAVITY_LS_ADDRESS="127.0.0.1:5387")
        env = self.calls()[0]["env"]
        self.assertIsNone(env["ANTIGRAVITY_CSRF_TOKEN"])
        self.assertIsNone(env["ANTIGRAVITY_LS_ADDRESS"])
        self.assertEqual(record["host"]["agent"], "antigravity")
        self.assertNotIn("csrf-not-real", json.dumps(record))

    def test_api_key_billing_is_flagged(self):
        record = self.run_review(ANTHROPIC_API_KEY="sk-test-not-real")
        self.assertTrue(any("ANTHROPIC_API_KEY" in note for note in record["notes"]))
        self.assertNotIn("sk-test-not-real", json.dumps(record))
        code, report = self.relay("preflight", ANTHROPIC_API_KEY="sk-test-not-real")
        self.assertEqual(code, 0, report)
        self.assertIs(report["auth"]["api_key_env"], True)
        self.assertNotIn("sk-test-not-real", json.dumps(report))

    def test_printed_records_leave_out_the_file_hash_baseline(self):
        record = self.run_review()
        self.assertNotIn("baseline", record)
        stored = json.loads((self.tmp / "crew" / "runs" / record["run_id"] / "run.json").read_text())
        self.assertIn("README.md", stored["baseline"]["paths"])
        code, status = self.relay("status", record["run_id"])
        self.assertNotIn("baseline", status)

    def test_worker_is_told_how_allowed_commands_are_matched(self):
        self.run_review()
        prompt = self.flag(self.calls()[0]["argv"], "--append-system-prompt")
        self.assertIn("not chained", prompt)
        self.assertIn("background command", prompt)
