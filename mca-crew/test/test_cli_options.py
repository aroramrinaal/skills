"""Options checked against `mca info` and their translation into `mca run` flags."""

from test_runner import RelayHarness  # puts the skill's scripts folder on sys.path

from mca_crew_lib.command import auto_max_duration  # noqa: E402
from fixtures.fake_mca import FEATURES  # noqa: E402


class CliOptionTests(RelayHarness):
    def refused(self, *args, **env):
        before = len(self.runs())
        code, result = self.relay("run", "--mode", "review", "--brief", "-", *args, **env)
        self.assertNotEqual(code, 0, result)
        self.assertEqual(len(self.runs()), before, "mca must not start for a refused request")
        return result

    def test_provider_model_and_effort_are_checked_against_mca_info(self):
        self.assertIn("configured providers", self.refused("--provider", "nope")["error"])
        error = self.refused("--model", "deepseek-flash", "--effort", "medium")["error"]
        self.assertIn("choose from: auto, low, high, max", error)
        error = self.refused("--provider", "deepseek", "--effort", "auto")["error"]
        self.assertIn("low, high, max", error)
        result = self.refused("--provider", "deepseek", FAKE_MCA_NO_KEYS="1")
        self.assertEqual(result["status"], "provider_unavailable")
        self.assertIn("DEEPSEEK_API_KEY", result["error"])

    def test_aliases_qualified_aliases_and_raw_ids_resolve(self):
        record = self.review("--model", "deepseek/deepseek-chat", "--effort", "high")
        self.assertEqual(record["target"]["provider"], "deepseek")
        self.assertEqual(record["target"]["alias"], "deepseek-chat")
        self.assertEqual(self.flag(self.last_argv(), "--model"), "deepseek/deepseek-chat")
        record = self.review("--model", "deepseek/deepseek-flash")  # an OpenRouter model id, not deepseek/<alias>
        self.assertEqual(record["target"], {"provider": "openrouter", "alias": "deepseek-flash",
                                            "id": "deepseek/deepseek-flash", "known": True, "currency": "USD"})
        record = self.review("--model", "vendor/brand-new-model")
        self.assertFalse(record["target"]["known"])
        self.assertTrue(any("raw model id" in note for note in record["notes"]))

    def test_sandbox_needs_a_backend(self):
        result = self.refused("--sandbox", FAKE_MCA_NO_SANDBOX="1")
        self.assertEqual(result["status"], "sandbox_unavailable")
        self.review("--sandbox")
        self.assertIn("--sandbox", self.last_argv())

    def test_scrub_env_is_on_by_default(self):
        self.review()
        self.assertIn("--scrub-env", self.last_argv())
        self.assertIn("--no-web", self.last_argv())  # no --web: mca never builds its web tools
        self.review("--no-scrub-env")
        self.assertNotIn("--scrub-env", self.last_argv())

    def test_passthrough_options(self):
        (self.repo / "shot.png").write_bytes(b"\x89PNG")
        self.review("--fallback-model", "deepseek-flash", "--openrouter-provider", "Cloudflare,Together",
                    "--attach", "README.md#1-1", "--image", "shot.png", "--web", "--max-cost", "0.25",
                    "--bash-timeout", "90", "--bash-timeout-max", "600", "--max-tool-calls", "12",
                    "--add-dir", str(self.tmp))
        argv = self.last_argv()
        self.assertEqual(self.flag(argv, "--fallback-model"), "deepseek-flash")
        self.assertEqual(self.flag(argv, "--openrouter-provider"), "Cloudflare,Together")
        self.assertEqual(self.flag(argv, "--attach"), "README.md#1-1")
        self.assertEqual(self.flag(argv, "--image"), str((self.repo / "shot.png").resolve()))
        self.assertEqual(self.flag(argv, "--tools"), "read,grep,git_status,bash,web_search,web_fetch")
        self.assertNotIn("--no-web", argv)
        self.assertEqual(self.flag(argv, "--max-cost"), "0.25")
        self.assertEqual(self.flag(argv, "--bash-timeout"), "90")
        self.assertEqual(self.flag(argv, "--bash-timeout-max"), "600")
        self.assertEqual(self.flag(argv, "--max-tool-calls"), "12")
        self.assertEqual(self.flag(argv, "--add-dir"), str(self.tmp))
        self.refused("--image", "missing.png")
        self.refused("--model", "sarvam/sarvam-m", "--image", "shot.png")  # no vision

    def test_swarm_paths_need_the_sandbox_and_are_inherited(self):
        self.assertIn("add --sandbox", self.refused("--deny-read", "tests/hidden")["error"])
        self.assertIn("add --sandbox", self.refused("--write-scope", "src")["error"])
        self.assertIn("deny-read", self.refused("--sandbox", "--deny-read", "x",
                                                FAKE_MCA_FEATURES=",".join(f for f in FEATURES if f != "deny-read"))["error"])
        first = self.review("--sandbox", "--deny-read", "tests/hidden", "--write-scope", "src", "--write-scope", "docs")
        argv = self.last_argv()
        self.assertEqual(self.flags(argv, "--deny-read"), ["tests/hidden"])
        self.assertEqual(self.flags(argv, "--write-scope"), ["src", "docs"])
        code, record = self.relay("run", "--resume", first["run_id"], "--brief", "-")
        self.assertEqual(code, 0, record)
        self.assertEqual(self.flags(self.last_argv(), "--write-scope"), ["src", "docs"])

    def test_compaction_and_duration_defaults(self):
        self.review()
        argv = self.last_argv()
        self.assertEqual(self.flag(argv, "--compact-at"), "120k")
        self.assertEqual(self.flag(argv, "--max-duration"), "1650s")
        self.review("--compact-at", "off", "--timeout", "90")
        argv, env = self.last_argv(), self.runs()[-1]["env"]
        self.assertNotIn("--compact-at", argv)
        self.assertNotIn("--max-duration", argv)
        self.assertEqual(env["MCA_COMPACT_AT"], "off")
        self.review("--compact-at", "200k", "--max-duration", "5m", "--timeout", "600")
        self.assertEqual(self.flag(self.last_argv(), "--compact-at"), "200k")
        self.assertEqual(self.flag(self.last_argv(), "--max-duration"), "300s")

    def test_auto_max_duration_leaves_room_for_the_final_answer(self):
        for timeout in (120, 300, 600, 1800, 7200):
            duration = auto_max_duration(timeout)
            self.assertLessEqual(duration + min(max(duration * .1, 30), 120) + 30, timeout)
        self.assertIsNone(auto_max_duration(60))

    def test_cost_currency_and_fallback_are_recorded(self):
        record = self.review("--provider", "sarvam", FAKE_MCA_SCENARIO="inr_cost")
        self.assertEqual(record["mca"]["cost"]["currency"], "INR")
        self.assertEqual(record["mca"]["cost"]["run"], 1.5)
        record = self.review(FAKE_MCA_SCENARIO="fallback")
        self.assertEqual(record["mca"]["fallback"]["to_model"], "deepseek/deepseek-flash")

    def test_data_dir_and_config(self):
        data = self.tmp / "worker-data"
        self.review(MCA_CREW_DATA_DIR=str(data))
        self.assertEqual(self.runs()[-1]["env"]["MCA_DATA_DIR"], str(data))
        self.refused("--config", str(self.tmp / "missing.json"))
        config = self.tmp / "config.json"
        config.write_text("{}")
        self.review("--config", str(config))
        self.assertEqual(self.flag(self.last_argv(), "--config"), str(config))
