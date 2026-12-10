"""A worker session's title, the run's short name, and the labels passed with --tag."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from test_runner import RelayHarness  # puts the skill's scripts folder on sys.path

from mca_crew_lib.labels import OWN_TAGS, clean_name, session_tags, session_title  # noqa: E402

RUN_ID = "20261210-004942-9c1c"


def a_record(mode="implement", host="codex", name="opencode-go", session=None):
    return {"run_id": RUN_ID, "mode": mode, "name": name, "host": {"agent": host, "session_id": session},
            "request": {"config": None}}


class LabelHarness(RelayHarness):
    def run_ok(self, *args, **env):
        code, record = self.relay("run", *args, "--brief", "-", **env)
        self.assertEqual(code, 0, record)
        return record

    def title(self):
        return self.flag(self.last_argv(), "--title")

    def tags(self):
        pairs = [tag.split("=", 1) for tag in self.flags(self.last_argv(), "--tag")]
        self.assertEqual(len(pairs), len(dict(pairs)), "each key is passed once")
        return dict(pairs)

    def user_tags(self):
        return {key: value for key, value in self.tags().items() if key not in OWN_TAGS}


class TitleTests(LabelHarness):
    def test_the_three_shapes(self):
        self.assertEqual(session_title(a_record()), "mca-crew codex · implement opencode-go · 9c1c")
        self.assertEqual(session_title(a_record("scout", name=None)), "mca-crew codex · scout · 9c1c")
        self.assertEqual(session_title(a_record(host=None)), "mca-crew · implement opencode-go · 9c1c")

    def test_a_long_title_shortens_only_the_name(self):
        title = session_title(a_record(host="h" * 48, name="n" * 48))
        self.assertEqual(len(title), 100)
        self.assertTrue(title.startswith(f"mca-crew {'h' * 48} · implement nnn"), title)
        self.assertTrue(title.endswith("n… · 9c1c"), title)

    def test_runs_and_forks_send_it_and_a_plain_resume_does_not(self):
        first = self.run_ok("--mode", "review", "--name", "auth audit", CODEX_THREAD_ID="t-1")
        self.assertEqual(self.title(), f"mca-crew codex · review auth audit · {first['run_id'][-4:]}")
        self.run_ok("--resume", first["run_id"], "--name", "other", CODEX_THREAD_ID="t-1", MCA_TAGS="team=core")
        self.assertNotIn("--title", self.last_argv())
        self.assertNotIn("--tag", self.last_argv())
        fork = self.run_ok("--resume", first["run_id"], "--fork", CODEX_THREAD_ID="t-1")
        self.assertEqual(self.title(), f"mca-crew codex · review auth audit · {fork['run_id'][-4:]}")
        self.assertEqual(self.tags()["run"], fork["run_id"])


class NameTests(LabelHarness):
    def test_cleanup(self):
        for given, expected in (("  fix \n\t login  ", "fix login"), ("a\x00b \x1b c‮", "ab c"),
                                ("bad\udcffbyte", "badbyte"), ("über 検索", "über 検索"),
                                ("", None), (" \x07 ", None), (None, None), (7, None),
                                ("x" * 48, "x" * 48), ("x" * 49, "x" * 47 + "…")):
            with self.subTest(given=given):
                self.assertEqual(clean_name(given), expected)

    def test_read_only_runs_have_no_default_name(self):
        for mode in ("scout", "review"):
            self.assertIsNone(self.run_ok("--mode", mode)["name"])
            self.assertNotIn("task", self.tags())

    def test_implement_runs_default_to_the_worktree(self):
        first = self.run_ok("--worktree", "fix-typo", "--name", "typo  in docs")
        self.assertEqual(first["name"], "typo in docs")
        reused = self.run_ok("--reuse-worktree", first["run_id"])
        self.assertEqual(reused["name"], "fix-typo")
        self.assertEqual(self.run_ok("--reuse-worktree", first["run_id"], "--name", "polish")["name"], "polish")
        self.assertEqual(self.run_ok("--worktree", "other")["name"], "other")

    def test_resume_and_fork_inherit_the_name(self):
        first = self.run_ok("--mode", "scout", "--name", "find limits")
        self.assertEqual(self.run_ok("--resume", first["run_id"])["name"], "find limits")
        self.assertEqual(self.run_ok("--resume", first["run_id"], "--fork")["name"], "find limits")
        self.assertEqual(self.run_ok("--resume", first["run_id"], "--fork", "--name", "new angle")["name"], "new angle")

    def test_older_records_without_a_name_still_work(self):
        review, implement = self.run_ok("--mode", "review"), self.run_ok("--worktree", "older")
        for record in (review, implement):
            path = Path(record["files"]["run_dir"]) / "run.json"
            saved = json.loads(path.read_text())
            del saved["name"]
            path.write_text(json.dumps(saved))
        code, rows = self.relay("list")
        self.assertEqual(code, 0, rows)
        self.assertEqual([row["name"] for row in rows], [None, None])
        self.assertIsNone(self.run_ok("--resume", review["run_id"])["name"])
        self.assertEqual(self.run_ok("--resume", implement["run_id"])["name"], "older")

    def test_list_shows_the_name(self):
        self.run_ok("--mode", "scout", "--name", "find limits")
        _, rows = self.relay("list")
        self.assertEqual(rows[0]["name"], "find limits")


class TagTests(LabelHarness):
    def config(self, text):
        path = self.tmp / "mca-config.json"
        path.write_text(text if isinstance(text, str) else json.dumps(text))
        return str(path)

    def test_the_exact_labels(self):
        record = self.run_ok("--worktree", "opencode-go", CODEX_THREAD_ID="thread-1")
        self.assertEqual(self.tags(), {"launcher": "mca-crew", "host": "codex", "host_session": "thread-1",
                                       "role": "implement", "run": record["run_id"], "task": "opencode-go"})
        record = self.run_ok("--mode", "scout")
        self.assertEqual(self.tags(), {"launcher": "mca-crew", "role": "scout", "run": record["run_id"]})

    def test_a_chat_id_mca_would_refuse_is_left_out(self):
        for chat, kept in (("c" * 256, True), ("c" * 257, False), ("c" * 400, False), ("a\nb", False)):
            with self.subTest(length=len(chat)):
                self.run_ok("--mode", "scout", CODEX_THREAD_ID=chat)
                self.assertEqual(self.tags().get("host_session"), chat if kept else None)
                self.assertEqual(self.tags()["host"], "codex")

    def test_an_mca_without_labels_gets_only_the_title(self):
        features = ("activity,bare,bash-allow,bash-deny,compact-at,include-patch,json,json-schema,keep-incomplete,"
                    "plan-bash,recover-length,scrub-env,session-id,title")
        self.run_ok("--mode", "scout", FAKE_MCA_FEATURES=features, MCA_TAGS="team=core")
        self.assertNotIn("--tag", self.last_argv())
        self.assertTrue(self.title().startswith("mca-crew · scout · "))

    def test_labels_from_the_environment_are_kept(self):
        config = self.config({"headless": {"tags": {"from": "config"}}})
        self.run_ok("--mode", "scout", MCA_TAGS=" team = core ,swarm=a=b,, bad key=1,plain,=x",
                    FAKE_MCA_CONFIG_PATH=config)
        self.assertEqual(self.user_tags(), {"team": "core", "swarm": "a=b"})

    def test_labels_from_the_config_are_kept(self):
        config = self.config({"headless": {"tags": {"team": "core", "n": 3, "long": "x" * 257, "half": "\ud800"}}})
        self.run_ok("--mode", "scout", FAKE_MCA_CONFIG_PATH=config, MCA_TAGS="  ")
        self.assertEqual(self.user_tags(), {"team": "core"})
        self.run_ok("--mode", "scout", "--config", config)
        self.assertEqual(self.user_tags(), {"team": "core"})

    def test_the_relays_labels_win_a_clash(self):
        # `host` too, though the relay has no value for it here: mca shows it as the calling agent.
        record = self.run_ok("--mode", "scout", MCA_TAGS="role=boss,run=1,launcher=me,host=laptop,task=t,team=core")
        self.assertEqual(self.tags(), {"launcher": "mca-crew", "role": "scout", "run": record["run_id"],
                                       "team": "core"})

    def test_an_unreadable_or_odd_config_never_fails_the_run(self):
        paths = [str(self.tmp / "missing.json"), str(self.tmp)]
        for path in paths:
            self.run_ok("--mode", "scout", FAKE_MCA_CONFIG_PATH=path)
            self.assertEqual(self.user_tags(), {})
        for text in ("not json", "[]", "null", '"x"', "{}", '{"headless": null}', '{"headless": []}',
                     '{"headless": {"tags": ["a=b"]}}', '{"headless": {"tags": null}}'):
            with self.subTest(text=text):
                self.run_ok("--mode", "scout", FAKE_MCA_CONFIG_PATH=self.config(text))
                self.assertEqual(self.user_tags(), {})

    def test_user_labels_are_dropped_past_mcas_limit(self):
        many = ",".join(f"k{n}=v" for n in range(40))
        with patch.dict(os.environ, {"MCA_TAGS": many}, clear=True):
            tags = session_tags(a_record(session="thread-1"), {})
        self.assertEqual(len(tags), 32)
        self.assertEqual([tag.split("=")[0] for tag in tags[:6]], list(OWN_TAGS))
        self.assertEqual(tags[-1], "k25=v")
