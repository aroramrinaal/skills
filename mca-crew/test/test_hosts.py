"""The calling agent ("host") is recorded, named to the worker, kept out of the worker's environment,
and nested mca-crew runs stop at MCA_CREW_MAX_DEPTH."""

from pathlib import Path

from test_runner import RelayHarness


class HostTests(RelayHarness):
    def worker_prompt(self):
        return Path(self.flag(self.last_argv(), "--append-system-prompt-file")).read_text()

    def test_each_known_host_is_detected_from_its_chat_variable(self):
        cases = [
            ("CODEX_THREAD_ID", "codex", "Codex"),
            ("ANTIGRAVITY_CONVERSATION_ID", "antigravity", "Antigravity"),
            ("MCA_SESSION_ID", "mca", "mca"),
            ("OPENCODE_SESSION_ID", "opencode", "OpenCode"),
            ("PI_SESSION_ID", "pi", "Pi"),
            ("CURSOR_SESSION_ID", "cursor", "Cursor"),
            ("CLAUDE_CODE_SESSION_ID", "claude-code", "Claude Code"),
        ]
        for variable, agent, name in cases:
            with self.subTest(agent=agent):
                record = self.review(**{variable: f"{agent}-chat-1"})
                self.assertEqual(record["host"], {"agent": agent, "name": name, "session_id": f"{agent}-chat-1",
                                                  "detection": f"env:{variable}"})
                self.assertIn(f"started by another coding agent ({name}) through mca-crew", self.worker_prompt())

    def test_unknown_host_still_runs_with_neutral_worker_rules(self):
        record = self.review()
        self.assertIsNone(record["host"]["agent"])
        prompt = self.worker_prompt()
        self.assertIn("started by another coding agent through mca-crew", prompt)
        self.assertIn("The calling agent reviews and lands the work.", prompt)

    def test_agent_started_from_a_claude_code_terminal_is_named_first(self):
        record = self.review(CODEX_THREAD_ID="thread-9", CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="outer")
        self.assertEqual(record["host"]["agent"], "codex")
        self.assertEqual(record["host"]["also_detected"], ["claude-code"])
        self.assertTrue(any("MCA_CREW_HOST" in note for note in record["notes"]))

    def test_custom_harness_names_itself(self):
        record = self.review(MCA_CREW_HOST="my-agent", MCA_CREW_HOST_SESSION="chat-42", CODEX_THREAD_ID="outer")
        self.assertEqual(record["host"], {"agent": "my-agent", "name": "my-agent", "session_id": "chat-42",
                                          "detection": "env:MCA_CREW_HOST"})
        self.assertIn("(my-agent)", self.worker_prompt())

    def test_host_control_and_outer_session_variables_never_reach_the_worker(self):
        self.review(ANTIGRAVITY_CSRF_TOKEN="secret", ANTIGRAVITY_LS_ADDRESS="127.0.0.1:1", CLAUDECODE="1",
                    CLAUDE_CODE_SESSION_ID="cc", CLAUDE_CODE_MESSAGING_TOKEN="token", MCA_SESSION_ID="ses_outer",
                    MCA_SESSION_FILE="/tmp/outer.jsonl", MCA_CLAUDE_COMPAT="1", MCA_NO_SESSION="1",
                    CODEX_THREAD_ID="thread-1")
        env = self.runs()[-1]["env"]
        for name in ("ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
                     "CLAUDE_CODE_MESSAGING_TOKEN", "MCA_SESSION_ID", "MCA_SESSION_FILE", "MCA_CLAUDE_COMPAT",
                     "MCA_NO_SESSION"):
            self.assertIsNone(env[name], name)
        self.assertEqual(env["CODEX_THREAD_ID"], "thread-1")  # harmless ids pass; --scrub-env hides them from bash

    def test_worker_sees_one_more_hop_and_nesting_stops_at_the_limit(self):
        self.review()
        self.assertEqual(self.runs()[-1]["env"]["MCA_CREW_DEPTH"], "1")
        code, record = self.relay("run", "--mode", "review", "--brief", "-", MCA_CREW_DEPTH="1")
        self.assertEqual(code, 2)
        self.assertEqual(record["status"], "recursion_blocked")
        code, report = self.relay("preflight", MCA_CREW_DEPTH="1")
        self.assertFalse(report["ok"])
        self.review(MCA_CREW_DEPTH="1", MCA_CREW_MAX_DEPTH="2")
        self.assertEqual(self.runs()[-1]["env"]["MCA_CREW_DEPTH"], "2")

    def test_list_current_filters_by_the_callers_chat(self):
        mine = self.review(CODEX_THREAD_ID="thread-a")
        self.review(CODEX_THREAD_ID="thread-b")
        code, rows = self.relay("list", "--current", CODEX_THREAD_ID="thread-a")
        self.assertEqual(code, 0, rows)
        self.assertEqual([row["run_id"] for row in rows], [mine["run_id"]])
        code, error = self.relay("list", "--current")
        self.assertEqual(code, 2, error)
