"""The calling agent ("host") is recorded, named to the worker, and used to filter runs."""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

from test_runner import RELAY, RelayHarness

spec = importlib.util.spec_from_file_location("crew_relay_hosts", RELAY)
relay_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay_module)


class HostTests(RelayHarness):
    def review(self, **env):
        code, record = self.relay("run", "--mode", "review", "--brief", "-", **env)
        self.assertEqual(code, 0, record)
        return record

    def worker_prompt(self, index=-1):
        return self.flag(self.calls()[index]["argv"], "--append-system-prompt")

    def test_each_known_host_is_detected_from_its_chat_variable(self):
        cases = [
            ("CODEX_THREAD_ID", "codex", "Codex"),
            ("ANTIGRAVITY_CONVERSATION_ID", "antigravity", "Antigravity"),
            ("MCA_SESSION_ID", "mca", "mca"),
            ("OPENCODE_SESSION_ID", "opencode", "OpenCode"),
            ("PI_SESSION_ID", "pi", "Pi"),
        ]
        for variable, agent, name in cases:
            with self.subTest(agent=agent):
                record = self.review(**{variable: f"{agent}-chat-1"})
                self.assertEqual(record["host"], {"agent": agent, "name": name, "session_id": f"{agent}-chat-1",
                                                  "detection": f"env:{variable}"})
                self.assertIn(f"started by another coding agent ({name}) through claude-crew", self.worker_prompt())

    def test_unknown_host_still_runs_with_neutral_worker_rules(self):
        record = self.review()
        self.assertIsNone(record["host"]["agent"])
        prompt = self.worker_prompt()
        self.assertIn("started by another coding agent through claude-crew", prompt)
        self.assertIn("The calling agent reviews and lands the work.", prompt)
        self.assertNotIn("Codex", prompt)

    def test_presence_variable_names_the_host_without_a_chat_id(self):
        record = self.review(ANTIGRAVITY_PROJECT_ID="outside-of-project")
        self.assertEqual(record["host"]["agent"], "antigravity")
        self.assertIsNone(record["host"]["session_id"])

    def test_custom_harness_names_itself(self):
        record = self.review(CLAUDE_CREW_HOST="my-agent", CLAUDE_CREW_HOST_SESSION="chat-42", CODEX_THREAD_ID="outer")
        self.assertEqual(record["host"], {"agent": "my-agent", "name": "my-agent", "session_id": "chat-42",
                                          "detection": "env:CLAUDE_CREW_HOST"})
        self.assertIn("(my-agent)", self.worker_prompt())

    def test_explicit_known_host_borrows_its_chat_variable(self):
        record = self.review(CLAUDE_CREW_HOST="Antigravity", ANTIGRAVITY_CONVERSATION_ID="conv-1", CODEX_THREAD_ID="outer")
        self.assertEqual(record["host"]["agent"], "antigravity")
        self.assertEqual(record["host"]["session_id"], "conv-1")

    def test_invalid_explicit_host_is_ignored(self):
        record = self.review(CLAUDE_CREW_HOST="Bad Agent; rm -rf ~", MCA_SESSION_ID="ses_1")
        self.assertEqual(record["host"]["agent"], "mca")
        self.assertNotIn("rm -rf", self.worker_prompt())

    def test_nested_agents_pick_the_first_and_say_so(self):
        record = self.review(CODEX_THREAD_ID="thread-1", CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="cc-1")
        self.assertEqual(record["host"]["agent"], "codex")
        self.assertEqual(record["host"]["also_detected"], ["claude-code"])
        self.assertTrue(any("CLAUDE_CREW_HOST" in note for note in record["notes"]))

    def test_list_current_filters_by_the_callers_chat(self):
        first = self.review(CODEX_THREAD_ID="thread-1")
        second = self.review(CODEX_THREAD_ID="thread-2")
        code, rows = self.relay("list", "--current", CODEX_THREAD_ID="thread-1")
        self.assertEqual(code, 0, rows)
        self.assertEqual([row["run_id"] for row in rows], [first["run_id"]])
        self.assertEqual(rows[0]["host"], "codex")
        code, rows = self.relay("list")
        self.assertEqual({row["run_id"] for row in rows}, {first["run_id"], second["run_id"]})
        code, result = self.relay("list", "--current")
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "usage_error")

    def test_resumed_run_records_the_host_that_resumed_it(self):
        first = self.review(CODEX_THREAD_ID="thread-1")
        code, second = self.relay("run", "--resume", first["run_id"], "--brief", "-",
                                  ANTIGRAVITY_CONVERSATION_ID="conv-9")
        self.assertEqual(code, 0, second)
        self.assertEqual(second["host"]["agent"], "antigravity")
        self.assertIn("(Antigravity)", self.worker_prompt())

    def test_default_state_folder_is_claude_crew(self):
        env = {name: value for name, value in os.environ.items() if name != "CLAUDE_CREW_HOME"}
        env["HOME"] = str(self.tmp / "home")
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(relay_module.crew_home(), (self.tmp / "home" / ".claude-crew").resolve())
        record = self.review()
        self.assertEqual(record["schema"], "claude-crew.run/v1")
        self.assertTrue(Path(record["files"]["run_dir"]).is_relative_to(self.tmp / "crew"))
