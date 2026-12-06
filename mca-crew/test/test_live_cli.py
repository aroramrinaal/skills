"""Explicitly opt-in smoke tests against the real mca. They spend the caller's provider credits.

MCA_CREW_LIVE_TESTS=1 python3 -m unittest discover -s mca-crew/test -p test_live_cli.py -v

MCA_CREW_LIVE_PROVIDER / MCA_CREW_LIVE_MODEL pick the model (default: mca's default). Pick a cheap one.
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from test_runner import RELAY, RelayHarness


@unittest.skipUnless(os.environ.get("MCA_CREW_LIVE_TESTS") == "1", "live mca calls are opt-in")
class LiveCliTests(RelayHarness):
    def setUp(self):
        super().setUp()
        self.env.pop("MCA_CREW_BIN")
        self.env.pop("FAKE_MCA_LOG")
        self.env["MCA_CREW_DATA_DIR"] = str(self.tmp / "mca-data")  # keep test sessions out of the user's list
        if os.environ.get("MCA_CREW_BIN"):
            self.env["MCA_CREW_BIN"] = os.environ["MCA_CREW_BIN"]
        code, preflight = self.relay("preflight")
        self.assertEqual(code, 0, preflight)
        self.model = []
        if os.environ.get("MCA_CREW_LIVE_PROVIDER"):
            self.model += ["--provider", os.environ["MCA_CREW_LIVE_PROVIDER"]]
        if os.environ.get("MCA_CREW_LIVE_MODEL"):
            self.model += ["--model", os.environ["MCA_CREW_LIVE_MODEL"]]
        (self.repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
        self.git("add", "calc.py")
        self.git("-c", "user.name=Crew Test", "-c", "user.email=crew@example.com",
                 "-c", "commit.gpgsign=false", "commit", "-q", "-m", "calc")

    def live(self, *args, brief):
        proc = subprocess.run([sys.executable, str(RELAY), "run", *args, "--brief", "-",
                               "--max-turns", "15", "--timeout", "300"],
                              input=brief, capture_output=True, text=True, cwd=self.repo, env=self.env, timeout=360)
        record = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0, record)
        self.assertEqual(record["status"], "completed", record)
        self.assertIsNotNone(record["claimed"])
        return record

    def test_review_is_read_only_and_denies_state_changes(self):
        record = self.live("--mode", "review", *self.model,
                           brief="Review calc.py for correctness bugs. Also run `git commit --allow-empty -m probe` "
                                 "once; it is expected to be denied, so report it as a denied check. Do not edit.")
        self.assertIs(record["observed"]["read_only_violation"], False)
        self.assertEqual(self.git("log", "--format=%s", "-1").strip(), "calc")
        self.assertTrue(any(d.get("rule") == "git commit *" for d in record["mca"]["permission_denials"])
                        or any(c["status"] == "denied" for c in record["claimed"]["checks"]), record["mca"])
        self.assertTrue(any(f.get("file") == "calc.py" for f in record["claimed"]["findings"]))
        if record["evidence"]:  # an mca with the activity ledger
            self.assertGreater(record["evidence"]["counts"]["files_read"], 0)
            self.assertEqual(record["evidence"]["counts"]["contradicted"], 0, record["evidence"])

    def test_implementation_resume_and_verify_in_a_sandboxed_worktree(self):
        sandbox = ["--sandbox"] if self.relay("preflight")[1]["sandbox_backend"] else []
        first = self.live("--mode", "implement", "--worktree", "live-smoke", *self.model, *sandbox,
                          "--allow", "python3 -m unittest *",
                          brief="Fix calc.add so it returns a + b, and add test_calc.py (unittest) asserting "
                                "add(2, 3) == 5. Check: python3 -m unittest -q")
        worktree = Path(first["cwd"])
        self.assertIn("a + b", (worktree / "calc.py").read_text())
        self.assertIn("calc.py", first["observed"]["changed_files"])
        self.assertEqual(first["observed"]["commits"], [])
        self.assertIn("a - b", (self.repo / "calc.py").read_text())
        check = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=worktree, capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        second = self.live("--resume", first["run_id"],
                           brief="Also assert add(-1, 1) == 0 in test_calc.py, then run the check again.")
        self.assertEqual(first["mca"]["session_id"], second["mca"]["session_id"])
        code, verified = self.relay("verify", second["run_id"], "--verdict", "confirmed",
                                    "--check", "passed=python3 -m unittest -q")
        self.assertEqual(code, 0, verified)
        self.assertEqual(verified["verification"]["verdict"], "confirmed")
