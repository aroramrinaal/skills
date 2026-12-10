"""`relay.py messages`: an mca session's prompts and final responses, picked by number."""

import json
import unittest
from pathlib import Path

from test_runner import RelayHarness

SESSION = "ses_0123456789abAbCdEfGhIjKlMn"  # no relay run has it
OLD_FEATURES = ("bare,bash-allow,bash-deny,compact-at,include-patch,json,json-schema,keep-incomplete,plan-bash,"
                "scrub-env,session-id,title")  # everything a default run needs, without session-messages
AT = "2026-12-10T10:00:00.000Z"
REPORT = {"status": "complete", "summary": "Found it.", "findings": [], "note": None, "empty": ""}
LONG = "The answer.\n" + "x" * 20_000 + "\nend ✓"


def prompt(number, text, steers=()):
    return {"number": number, "turn": (number + 1) // 2, "role": "user", "at": AT, "text": text, "steers": list(steers)}


def response(number, text=None, status="done", **fields):
    return {"number": number, "turn": number // 2, "role": "assistant", "at": AT, "status": status,
            "stop_reason": None, "error": None, "provider": "openrouter", "model": "z-ai/glm-flash",
            "text": text, "structured_output": None, **fields}


CHAT = [prompt(1, "Where is the greeting?"), response(2, json.dumps(REPORT), structured_output=REPORT),
        prompt(3, "And the farewell?", steers=["Skip the tests."]), response(4, LONG),
        prompt(5, "Summarize both."), response(6, "Both are in README.md.")]


class MessagesTests(RelayHarness):
    def messages(self, *args, chat=CHAT, **env):
        return self.relay("messages", *args, FAKE_MCA_CHAT=json.dumps(chat), **env)

    def calls(self):
        path = Path(str(self.log) + ".messages")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_without_a_number_it_prints_the_outline(self):
        code, view = self.messages(SESSION)
        self.assertEqual(code, 0, view)
        self.assertEqual((view["session_id"], view["total"]), (SESSION, 6))
        self.assertEqual([m["number"] for m in view["messages"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual([m["role"] for m in view["messages"]], ["user", "assistant"] * 3)
        self.assertEqual(view["messages"][3]["chars"], len(LONG))
        for message in view["messages"]:
            self.assertIn("preview", message)
            self.assertNotIn("text", message)
            self.assertNotIn("structured_output", message)
        self.assertEqual(self.calls()[0]["argv"], ["sessions", "messages", "--json", SESSION])

    def test_the_fifth_message_of_three_turns_is_a_prompt(self):
        code, view = self.messages(SESSION, "5")
        self.assertEqual(code, 0, view)
        # A session without a relay run has no run_id; the empty `steers` is left out.
        self.assertEqual(view, {"session_id": SESSION, "total": 6, "messages": [
            {"number": 5, "turn": 3, "role": "user", "at": AT, "text": "Summarize both."}]})

    def test_last_is_the_newest_response_without_null_fields(self):
        code, view = self.messages(SESSION, "last")
        self.assertEqual(code, 0, view)
        self.assertEqual(view["messages"], [
            {"number": 6, "turn": 3, "role": "assistant", "at": AT, "status": "done", "provider": "openrouter",
             "model": "z-ai/glm-flash", "text": "Both are in README.md."}])

    def test_the_selector_reaches_mca_untouched(self):
        for which, numbers in (("last-1", [5]), ("2..4", [2, 3, 4]), ("3..last", [3, 4, 5, 6]), ("1,5", [1, 5]),
                               ("all", [1, 2, 3, 4, 5, 6])):
            with self.subTest(which=which):
                code, view = self.messages(SESSION, which)
                self.assertEqual(code, 0, view)
                self.assertEqual([m["number"] for m in view["messages"]], numbers)
                self.assertEqual(self.calls()[-1]["argv"], ["sessions", "messages", "--json", SESSION, which])

    def test_a_report_comes_whole_and_without_its_duplicate_text(self):
        code, view = self.messages(SESSION, "2")
        self.assertEqual(code, 0, view)
        self.assertNotIn("text", view["messages"][0])
        self.assertEqual(view["messages"][0]["structured_output"], REPORT)  # its own empty values are kept

    def test_long_text_and_steers_come_back_whole(self):
        code, view = self.messages(SESSION, "3..4")
        self.assertEqual(code, 0, view)
        self.assertEqual(view["messages"][0]["steers"], ["Skip the tests."])
        self.assertEqual(view["messages"][1]["text"], LONG)

    def test_a_response_that_is_not_done_exits_1_with_its_json(self):
        cases = [("running", {}), ("error", {"stop_reason": "provider_error", "error": "429 rate limited"})]
        for status, fields in cases:
            with self.subTest(status=status):
                chat = CHAT[:5] + [response(6, status=status, **fields)]
                code, view = self.messages(SESSION, "last", chat=chat)
                self.assertEqual(code, 1)
                message = view["messages"][0]
                self.assertEqual(message["status"], status)
                self.assertEqual({key: message[key] for key in fields}, fields)
                self.assertNotIn("text", message)
                code, view = self.messages(SESSION, "5", chat=chat)
                self.assertEqual(code, 0, view)

    def test_mcas_own_errors_are_passed_on(self):
        code, view = self.messages(SESSION, "9")
        self.assertEqual((code, view["status"]), (1, "error"))
        self.assertIn("Message 9 is out of range: the session has 6 messages.", view["error"])
        code, view = self.messages(SESSION, "fifth")
        self.assertEqual((code, view["status"]), (1, "error"))
        self.assertIn("Bad message selector", view["error"])
        code, view = self.relay("messages", SESSION)
        self.assertEqual((code, view["status"]), (1, "error"))
        self.assertIn(f"No session {SESSION}.", view["error"])

    def test_an_unknown_schema_is_refused(self):
        code, view = self.messages(SESSION, FAKE_MCA_MESSAGES_SCHEMA="2")
        self.assertEqual((code, view["status"]), (1, "mca_incompatible"))
        self.assertIn("schema 2", view["error"])

    def test_a_run_id_means_its_whole_session(self):
        first = self.review()
        second = self.review("--resume", first["run_id"])
        session = first["mca"]["session_id"]
        for run in (first, second):
            code, view = self.messages(run["run_id"], "last")
            self.assertEqual(code, 0, view)
            self.assertEqual((view["run_id"], view["session_id"]), (run["run_id"], session))
            self.assertEqual(view["messages"][0]["number"], 6)
            self.assertEqual(self.calls()[-1]["argv"][3], session)
        code, view = self.messages(session, "last")
        self.assertEqual(code, 0, view)
        self.assertNotIn("run_id", view)
        self.assertEqual(len(self.runs()), 2, "messages must not start mca run")

    def test_a_fork_without_a_session_id_yet_is_refused(self):
        first = self.review()
        code, fork = self.relay("run", "--resume", first["run_id"], "--fork", "--background", "--brief", "-",
                                FAKE_MCA_SCENARIO="sleep")
        self.assertEqual(code, 0, fork)
        self.addCleanup(self.relay, "cancel", fork["run_id"])
        code, view = self.messages(fork["run_id"])
        self.assertEqual((code, view["status"]), (1, "error"))
        self.assertIn("no mca session id yet", view["error"])
        self.assertEqual(self.calls(), [])

    def test_an_unknown_reference_is_a_usage_error(self):
        for ref in ("20200101-000000-abcd", "ses_short"):
            with self.subTest(ref=ref):
                code, view = self.messages(ref)
                self.assertEqual((code, view["status"]), (2, "usage_error"))
                self.assertIn(ref, view["error"])

    def test_a_selector_cannot_become_a_flag(self):
        for args in (["-1"], ["--", "--help"]):
            with self.subTest(args=args):
                code, view = self.messages(SESSION, *args)
                self.assertEqual((code, view["status"]), (2, "usage_error"))
                self.assertIn("can't start with '-'", view["error"])
        self.assertEqual(self.calls(), [])

    def test_an_older_mca_is_told_to_update_and_otherwise_works(self):
        record = self.review(FAKE_MCA_FEATURES=OLD_FEATURES)
        for ref in (record["run_id"], SESSION):
            with self.subTest(ref=ref):
                code, view = self.messages(ref, FAKE_MCA_FEATURES=OLD_FEATURES)
                self.assertEqual((code, view["status"]), (1, "mca_incompatible"))
                self.assertIn("mca update", view["error"])
                self.assertIn("status RUN --full", view["error"])
        self.assertEqual(self.calls(), [])
        code, report = self.relay("preflight", FAKE_MCA_FEATURES=OLD_FEATURES)
        self.assertEqual(code, 0, report)
        self.assertTrue(report["ok"])
        self.assertTrue(any("sessions messages" in note for note in report["notes"]), report["notes"])

    def test_the_workers_data_dir_is_passed_on(self):
        data = self.tmp / "worker-data"
        code, view = self.messages(SESSION, "last", MCA_CREW_DATA_DIR=str(data))
        self.assertEqual(code, 0, view)
        self.assertEqual(self.calls()[-1]["env"]["MCA_DATA_DIR"], str(data))

    def test_it_works_at_the_nesting_limit(self):
        code, view = self.messages(SESSION, "last", MCA_CREW_DEPTH="1")
        self.assertEqual(code, 0, view)
        self.assertEqual(self.runs(), [])


if __name__ == "__main__":
    unittest.main()
