"""Follow-ups: a fresh session in an existing worktree, the guard on large forks, effort-only forks, and the
compaction limit a run starts with or inherits."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from test_runner import RELAY, RelayHarness  # puts the skill's scripts folder on sys.path

from mca_crew_lib.constants import LARGE_FORK_TOKENS  # noqa: E402

LARGE, AT_LIMIT = str(LARGE_FORK_TOKENS + 1), str(LARGE_FORK_TOKENS)


class FollowupHarness(RelayHarness):
    def implement(self, *args, **env):
        """An implement run that leaves crew-was-here.txt uncommitted in its worktree."""
        code, record = self.relay("run", "--worktree", "feature", "--brief", "-", *args,
                                  **{"FAKE_MCA_SCENARIO": "edit", **env})
        self.assertEqual(code, 0, record)
        return record

    def resume(self, run_id, *args, **env):
        code, record = self.relay("run", "--resume", run_id, *args, "--brief", "-", **env)
        self.assertEqual(code, 0, record)
        return record

    def fork(self, run_id, *args, **env):
        record = self.resume(run_id, "--fork", *args, **env)
        self.assertIn("--fork", self.last_argv())
        return record

    def edit_request(self, record, drop=(), **values):
        """Rewrite a saved request, to stand in for a record from an older relay."""
        path = Path(record["files"]["run_dir"]) / "run.json"
        saved = json.loads(path.read_text())
        saved["request"].update(values)
        for key in drop:
            saved["request"].pop(key)
        path.write_text(json.dumps(saved))

    def refused(self, *args, **env):
        before = len(self.runs())
        code, result = self.relay("run", *args, "--brief", "-", **env)
        self.assertEqual(code, 2, result)
        self.assertEqual(result["status"], "usage_error")
        self.assertEqual(len(self.runs()), before, "mca must not start for a refused request")
        return result["error"]


class ReuseWorktreeTests(FollowupHarness):
    def reuse(self, run_id, *args, **env):
        code, record = self.relay("run", "--reuse-worktree", run_id, *args, "--brief", "-", brief="Polish it.", **env)
        self.assertEqual(code, 0, record)
        return record

    def test_fresh_session_keeps_the_worktree_and_its_uncommitted_files(self):
        first = self.implement()
        tree = Path(first["worktree"]["path"])
        (tree / "README.md").write_text("edited, not committed\n")
        second = self.reuse(first["run_id"], "--model", "deepseek-flash")
        self.assertEqual((tree / "README.md").read_text(), "edited, not committed\n")
        self.assertEqual((tree / "crew-was-here.txt").read_text(), "hello from the fake mca\n")
        call = self.runs()[-1]
        for absent in ("-r", "--fork"):
            self.assertNotIn(absent, call["argv"])
        self.assertEqual(Path(call["cwd"]).resolve(), tree.resolve())
        self.assertEqual(self.flag(call["argv"], "--mode"), "build")
        self.assertEqual(self.flag(call["argv"], "--model"), "deepseek-flash")
        self.assertEqual(self.flag(call["argv"], "--session-id"), second["mca"]["session_id"])
        self.assertNotEqual(second["mca"]["session_id"], first["mca"]["session_id"])
        self.assertEqual(second["mode"], "implement")
        self.assertEqual(second["worktree"], {**first["worktree"], "reused_from": first["run_id"]})
        self.assertIsNone(second["request"]["resume_from"])
        self.assertFalse(second["request"]["fork"])
        self.assertEqual(second["observed"]["changed_files"], ["README.md", "crew-was-here.txt"])
        self.assertTrue(any("include earlier work" in note for note in second["notes"]), second["notes"])

    def test_worker_is_told_to_build_on_the_existing_changes(self):
        first = self.implement()
        self.assertNotIn("earlier worker", Path(first["files"]["worker_prompt"]).read_text())
        second = self.reuse(first["run_id"])
        prompt = Path(second["files"]["worker_prompt"]).read_text()
        for needle in ("`git status`", "`git diff HEAD --stat`", "`git diff HEAD -- <path>`", "untracked files",
                       "output is cut", "do not revert"):
            self.assertIn(needle, prompt)
        # Resuming the new session keeps its system text, so the provider's cache still matches.
        code, third = self.relay("run", "--resume", second["run_id"], "--brief", "-")
        self.assertEqual(code, 0, third)
        self.assertEqual(self.flag(self.last_argv(), "-r"), second["mca"]["session_id"])
        self.assertEqual(Path(third["files"]["worker_prompt"]).read_text(), prompt)
        self.assertEqual(third["worktree"], second["worktree"])

    def test_nothing_is_inherited_from_the_earlier_request(self):
        first = self.implement("--model", "deepseek/deepseek-chat", "--effort", "high", "--allow", "pytest *",
                               "--deny", "make *", "--add-dir", str(self.tmp), "--max-turns", "7", "--max-cost", "2",
                               "--timeout", "600", "--sandbox", "--no-scrub-env", "--web")
        second = self.reuse(first["run_id"])
        self.assertEqual(second["request"]["overrides"], {})
        for key, value in {"provider": None, "model": None, "effort": None, "allow": [], "deny": [], "add_dirs": [],
                           "max_turns": 40, "max_cost": None, "timeout_s": 1800, "sandbox": False,
                           "scrub_env": True, "web": False}.items():
            self.assertEqual(second["request"][key], value, key)
        self.assertNotIn("pytest *", self.flags(self.last_argv(), "--bash-allow"))

    def test_a_reused_worktree_can_be_reused_again(self):
        first = self.implement()
        second = self.reuse(first["run_id"])
        third = self.reuse(second["run_id"], "--mode", "implement", "--cwd", first["worktree"]["path"])
        self.assertEqual(third["worktree"], {**first["worktree"], "reused_from": second["run_id"]})

    def test_short_view_does_not_credit_earlier_work_to_this_worker(self):
        first = self.implement()
        tree = first["worktree"]["path"]
        subprocess.run(["git", "-C", tree, "add", "-A"], check=True)
        subprocess.run(["git", "-C", tree, "-c", "user.name=Crew Test", "-c", "user.email=crew@example.com",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "earlier work"], check=True)
        view = self.reuse(first["run_id"], MCA_CREW_OUTPUT="")
        self.assertEqual(view["worktree"]["reused_from"], first["run_id"])
        self.assertEqual(view["changed_files"], ["crew-was-here.txt"])
        self.assertTrue(any("include earlier work" in flag for flag in view["flags"]), view["flags"])
        self.assertTrue(any("possibly from before this session" in flag and "earlier work" in flag
                            for flag in view["flags"]), view["flags"])
        self.assertFalse(any("COMMITS were made" in flag for flag in view["flags"]), view["flags"])

    def test_conflicting_options_are_refused(self):
        run_id = self.implement()["run_id"]
        for extra in (["--resume", run_id], ["--fork"], ["--resume", run_id, "--fork"],
                      ["--worktree", "other"], ["--base", "HEAD"]):
            with self.subTest(extra=extra):
                self.assertIn("can't be combined", self.refused("--reuse-worktree", run_id, *extra))
        self.assertIn("--cwd differs", self.refused("--reuse-worktree", run_id, "--cwd", str(self.repo)))
        for mode in ("scout", "review"):
            self.assertIn(f"--mode {mode} --cwd", self.refused("--reuse-worktree", run_id, "--mode", mode))

    def test_runs_without_a_usable_worktree_are_refused(self):
        review = self.review()
        self.assertIn("no worktree to reuse", self.refused("--reuse-worktree", review["run_id"]))
        for unknown in ("20200101-000000-abcd", ""):
            self.assertIn("no run found", self.refused("--reuse-worktree", unknown))
        first = self.implement()
        self.git("worktree", "remove", "--force", first["worktree"]["path"])
        self.assertIn("is gone", self.refused("--reuse-worktree", first["run_id"]))
        Path(first["worktree"]["path"]).mkdir()  # a plain folder in its place isn't the worktree
        self.assertIn("no longer a git worktree", self.refused("--reuse-worktree", first["run_id"]))

    def test_an_active_run_keeps_its_worktree(self):
        first = self.implement()
        busy = self.reuse(first["run_id"], "--background", FAKE_MCA_SCENARIO="sleep")
        self.addCleanup(self.relay, "cancel", busy["run_id"])
        # Asked through the finished run, the worktree still belongs to the active one.
        for args in (["--reuse-worktree", first["run_id"]], ["--resume", first["run_id"]]):
            code, result = self.relay("run", *args, "--brief", "-")
            self.assertEqual(code, 2, result)
            self.assertIn(f"run {busy['run_id']} owns", result["error"])
        code, result = self.relay("run", "--reuse-worktree", busy["run_id"], "--brief", "-")
        self.assertEqual(code, 2, result)
        self.assertIn("still active", result["error"])
        code, stopped = self.relay("cancel", busy["run_id"])
        self.assertEqual(code, 0, stopped)
        self.reuse(first["run_id"])

    def test_only_one_of_two_simultaneous_reuses_gets_the_worktree(self):
        first = self.implement()
        procs = [subprocess.Popen([sys.executable, str(RELAY), "run", "--reuse-worktree", first["run_id"],
                                   "--background", "--brief", "-"], cwd=self.repo,
                                  env=dict(self.env, FAKE_MCA_SCENARIO="sleep"),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(2)]
        for proc in procs:
            proc.stdin.write("Polish it.")
            proc.stdin.close()
            proc.stdin = None
        outcomes = [(proc, json.loads(proc.communicate(timeout=20)[0])) for proc in procs]
        for proc, result in outcomes:
            if proc.returncode == 0:
                self.addCleanup(self.relay, "cancel", result["run_id"])
        self.assertEqual(sorted(proc.returncode for proc in procs), [0, 2])


class ModelChangeTests(FollowupHarness):
    def test_resume_on_another_model_names_the_fresh_session_command(self):
        first = self.implement()
        error = self.refused("--resume", first["run_id"], "--model", "deepseek-flash")
        self.assertIn(f"relay.py run --reuse-worktree {first['run_id']} --model deepseek-flash", error)
        review = self.review()
        error = self.refused("--resume", review["run_id"], "--model", "deepseek-flash")
        self.assertIn(f"relay.py run --mode review --cwd {self.repo} --model deepseek-flash", error)
        self.assertNotIn("--reuse-worktree", error)

    def test_large_fork_onto_another_model_is_refused(self):
        first = self.implement(FAKE_MCA_CONTEXT="363652")
        error = self.refused("--resume", first["run_id"], "--fork", "--model", "deepseek-flash", "--effort", "low")
        for needle in ("363,652 tokens", "uncached at full input price", "--allow-large-fork",
                       f"relay.py run --reuse-worktree {first['run_id']} --provider openrouter "
                       "--model deepseek-flash --effort low"):
            self.assertIn(needle, error)

    def test_changing_only_the_provider_is_guarded_too(self):
        first = self.review("--model", "deepseek-flash", FAKE_MCA_CONTEXT=LARGE)
        error = self.refused("--resume", first["run_id"], "--fork", "--provider", "deepseek")
        self.assertIn(f"relay.py run --mode review --cwd {self.repo} --provider deepseek", error)

    def test_a_fork_at_the_limit_runs(self):
        first = self.review(FAKE_MCA_CONTEXT=AT_LIMIT)
        self.fork(first["run_id"], "--model", "deepseek-flash")

    def test_the_override_allows_a_large_fork(self):
        first = self.review(FAKE_MCA_CONTEXT=LARGE)
        self.fork(first["run_id"], "--model", "deepseek-flash", "--allow-large-fork")
        self.assertNotIn("--allow-large-fork", self.last_argv())
        self.assertIn("needs --fork", self.refused("--resume", first["run_id"], "--allow-large-fork"))

    def test_unknown_context_runs_with_a_note(self):
        first = self.review(FAKE_MCA_CONTEXT="none")
        forked = self.fork(first["run_id"], "--model", "deepseek-flash")
        self.assertTrue(any("context size is unknown" in note for note in forked["notes"]), forked["notes"])
        same = self.fork(first["run_id"], "--effort", "high")
        self.assertFalse(any("context size is unknown" in note for note in same["notes"]), same["notes"])

    def test_the_same_model_under_any_name_is_not_guarded(self):
        first = self.review(FAKE_MCA_CONTEXT=LARGE)  # mca's default, openrouter/glm-flash
        for name in ("glm-flash", "openrouter/glm-flash", "z-ai/glm-flash", "glm"):
            with self.subTest(name=name):
                self.fork(first["run_id"], "--model", name)

    def test_an_effort_only_fork_is_not_guarded(self):
        first = self.review("--model", "deepseek-flash", FAKE_MCA_CONTEXT=LARGE)
        self.fork(first["run_id"], "--effort", "high")
        self.assertEqual(self.flag(self.last_argv(), "--model"), "deepseek-flash")

    def test_the_guard_uses_the_sessions_newest_context(self):
        first = self.review(FAKE_MCA_CONTEXT="100")
        code, grown = self.relay("run", "--resume", first["run_id"], "--brief", "-", FAKE_MCA_CONTEXT=LARGE)
        self.assertEqual(code, 0, grown)
        error = self.refused("--resume", first["run_id"], "--fork", "--model", "deepseek-flash")
        self.assertIn(f"{int(LARGE):,} tokens", error)

    def test_records_from_before_these_fields_still_work(self):
        first = self.implement(FAKE_MCA_CONTEXT=LARGE)
        path = Path(first["files"]["run_dir"]) / "run.json"
        record = json.loads(path.read_text())
        record.pop("target")
        record["mca"].pop("context")
        self.assertNotIn("reused_from", record["worktree"])
        path.write_text(json.dumps(record))
        code, shown = self.relay("status", first["run_id"], MCA_CREW_OUTPUT="")
        self.assertEqual(code, 0, shown)
        forked = self.fork(first["run_id"], "--model", "deepseek-flash")
        self.assertTrue(any("context size is unknown" in note for note in forked["notes"]), forked["notes"])
        code, resumed = self.relay("run", "--resume", first["run_id"], "--brief", "-")
        self.assertEqual(code, 0, resumed)


class EffortForkTests(FollowupHarness):
    def ran_on(self, record):
        return record["mca"]["provider"], record["mca"]["model"], record["mca"]["effort"]

    def test_effort_changes_on_a_session_started_on_the_default_model(self):
        first = self.review(FAKE_MCA_CONTEXT=LARGE)
        self.assertIsNone(first["request"]["model"])
        forked = self.fork(first["run_id"], "--effort", "high")
        self.assertEqual(self.ran_on(forked), ("openrouter", "z-ai/glm-flash", "high"))
        self.assertEqual((forked["request"]["provider"], forked["request"]["model"]), ("openrouter", "glm-flash"))
        self.assertEqual(forked["target"]["id"], "z-ai/glm-flash")
        self.assertEqual(forked["request"]["overrides"], {"effort": "high"})

    def test_the_session_model_is_used_after_the_default_changes(self):
        first = self.review()
        # deepseek-chat, the default by now, has no `auto`; the session's glm-flash does.
        forked = self.fork(first["run_id"], "--effort", "auto", FAKE_MCA_DEFAULT_PROVIDER="deepseek")
        self.assertEqual(self.ran_on(forked), ("openrouter", "z-ai/glm-flash", "auto"))
        plain = self.fork(first["run_id"], FAKE_MCA_DEFAULT_PROVIDER="deepseek")
        self.assertEqual(plain["target"]["id"], "z-ai/glm-flash")
        self.assertEqual(plain["mca"]["model"], "z-ai/glm-flash")

    def test_effort_changes_on_explicit_models_and_raw_ids(self):
        for name, provider, model, passed in (
                ("deepseek/deepseek-chat", "deepseek", "deepseek-chat", "deepseek-chat"),
                ("deepseek/deepseek-flash", "openrouter", "deepseek/deepseek-flash", "deepseek-flash"),
                ("vendor/some-model-7b", "openrouter", "vendor/some-model-7b", "vendor/some-model-7b")):
            with self.subTest(name=name):
                first = self.review("--model", name)
                forked = self.fork(first["run_id"], "--effort", "low")
                self.assertEqual(self.ran_on(forked), (provider, model, "low"))
                self.assertEqual(self.flag(self.last_argv(), "--provider"), provider)
                self.assertEqual(self.flag(self.last_argv(), "--model"), passed)

    def test_after_a_fallback_the_fork_stays_on_the_sessions_own_model(self):
        first = self.review("--fallback-model", "deepseek-flash", FAKE_MCA_SCENARIO="fallback")
        self.assertEqual(first["mca"]["model"], "deepseek/deepseek-flash")
        # mca itself goes back to the model the session began with, on a plain fork too.
        self.assertEqual(self.fork(first["run_id"])["mca"]["model"], "z-ai/glm-flash")
        forked = self.fork(first["run_id"], "--effort", "high")
        self.assertEqual(self.ran_on(forked), ("openrouter", "z-ai/glm-flash", "high"))

    def test_an_effort_the_session_model_lacks_is_refused(self):
        first = self.review()
        error = self.refused("--resume", first["run_id"], "--fork", "--effort", "medium")
        self.assertIn("isn't offered by openrouter/glm-flash; choose from: auto, low, high, max", error)
        error = self.refused("--resume", first["run_id"], "--fork", "--effort", "none",
                             FAKE_MCA_DEFAULT_PROVIDER="sarvam")  # today's default has it, the session's doesn't
        self.assertIn("isn't offered by openrouter/glm-flash", error)

    def test_a_session_without_a_record_needs_a_model_to_change_effort(self):
        session = "ses_0123456789ab" + "A" * 14
        args = ("--mode", "review", "--cwd", str(self.repo), "--fork")
        self.assertIn("add --model", self.refused("--resume", session, *args, "--effort", "high"))
        forked = self.resume(session, *args, "--model", "glm-flash", "--effort", "high")
        self.assertEqual(self.ran_on(forked), ("openrouter", "z-ai/glm-flash", "high"))
        plain = self.resume(session, *args)  # neither changes: mca keeps the session's own
        self.assertIsNone(plain["target"])
        self.assertEqual(plain["mca"]["model"], "z-ai/glm-flash")

    def test_a_fork_that_changes_nothing_keeps_model_and_effort(self):
        first = self.review("--effort", "low")
        forked = self.fork(first["run_id"])
        self.assertNotIn("--model", self.last_argv())
        self.assertEqual(self.ran_on(forked), ("openrouter", "z-ai/glm-flash", "low"))

    def test_the_named_provider_does_not_stick_to_a_later_model_change(self):
        first = self.review()
        second = self.fork(first["run_id"], "--effort", "high")
        third = self.fork(second["run_id"], "--model", "deepseek/deepseek-chat")
        self.assertEqual(self.ran_on(third), ("deepseek", "deepseek-chat", "high"))


class CompactionLimitTests(FollowupHarness):
    def limit(self, record):
        """The recorded limit, checked against what mca was given."""
        argv, recorded = self.last_argv(), record["request"]["compact_at"]
        self.assertEqual(self.flag(argv, "--compact-at") if "--compact-at" in argv else "off", recorded)
        return recorded, record["request"]["compact_at_auto"]

    def test_the_default_is_the_lower_of_120k_and_75_percent(self):
        for model, expected in (("glm-flash", "120k"),               # 1M window
                                ("deepseek/deepseek-chat", "75"),    # 128k window: 96k
                                ("sarvam/sarvam-m", "120k"),         # 160k window: 120k either way
                                ("deepseek-flash", "120k"),          # window not in the config
                                ("vendor/some-model-7b", "120k")):   # model not in the config
            with self.subTest(model=model):
                self.assertEqual(self.limit(self.review("--model", model)), (expected, True))

    def test_an_explicit_limit_wins_and_survives_resumes_and_forks(self):
        for value in ("75", "300k", "off"):
            with self.subTest(value=value):
                first = self.review("--compact-at", value)
                self.assertEqual(self.limit(first), (value, False))
                second = self.resume(first["run_id"])
                self.assertEqual(self.limit(second), (value, False))
                third = self.fork(second["run_id"], "--model", "deepseek/deepseek-chat")
                self.assertEqual(self.limit(third), (value, False))

    def test_a_resume_keeps_an_automatic_limit(self):
        first = self.review("--model", "deepseek/deepseek-chat")
        second = self.resume(first["run_id"])
        self.assertEqual(self.limit(second), ("75", True))
        self.assertEqual(self.limit(self.resume(second["run_id"], "--compact-at", "60")), ("60", False))

    def test_a_fork_onto_another_model_works_an_automatic_limit_out_again(self):
        small = self.resume(self.review("--model", "deepseek/deepseek-chat")["run_id"])
        self.assertEqual(self.limit(self.fork(small["run_id"], "--model", "openrouter/glm-flash")), ("120k", True))
        large = self.review("--model", "glm-flash")
        self.assertEqual(self.limit(self.fork(large["run_id"], "--model", "deepseek/deepseek-chat")), ("75", True))

    def test_old_records_keep_75_until_the_model_changes(self):
        first = self.review()
        self.edit_request(first, drop=["compact_at_auto"], compact_at="75")
        self.assertEqual(self.limit(self.resume(first["run_id"])), ("75", True))
        self.assertEqual(self.limit(self.fork(first["run_id"], "--effort", "high")), ("75", True))
        self.assertEqual(self.limit(self.fork(first["run_id"], "--model", "glm-flash")), ("75", True))
        self.assertEqual(self.limit(self.fork(first["run_id"], "--model", "deepseek-flash")), ("120k", True))

    def test_old_records_with_any_other_limit_count_as_explicit(self):
        for request in ({"compact_at": "200k"}, {"compact_at": "off"},
                        {"compact_at": "75", "overrides": {"compact_at": "75"}}):
            with self.subTest(request=request):
                first = self.review()
                self.edit_request(first, drop=["compact_at_auto"], **request)
                forked = self.fork(first["run_id"], "--model", "deepseek-flash")
                self.assertEqual(self.limit(forked), (request["compact_at"], False))

    def test_a_reused_worktree_starts_with_its_own_default(self):
        first = self.implement("--compact-at", "300k")
        code, second = self.relay("run", "--reuse-worktree", first["run_id"], "--model", "deepseek/deepseek-chat",
                                  "--brief", "-")
        self.assertEqual(code, 0, second)
        self.assertEqual(self.limit(second), ("75", True))


if __name__ == "__main__":
    unittest.main()
