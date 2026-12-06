"""Stand-in for the `mca` CLI, so relay tests never call a model.

FAKE_MCA_SCENARIO picks what `mca run` does: success (default), edit, tracked_edit, commit,
budget_stop, provider_error, session_busy, structured_failed, fallback, inr_cost, garbage, sleep,
term_result (sleeps, prints an interrupted result on SIGTERM), descendant, missing_report,
invalid_report, invalid_nested_report.
With --include-activity the result carries a ledger: FAKE_MCA_ACTIVITY (JSON) or one where the
report's `pytest -q` check ran and passed and README.md line 1 was read.
`info --json` follows FAKE_MCA_FEATURES (comma list), FAKE_MCA_NO_KEYS, FAKE_MCA_DEFAULT_NO_KEY,
FAKE_MCA_NO_SANDBOX and FAKE_MCA_INFO_FAIL. Each run appends its argv, cwd, stdin and selected
environment to the JSON-lines file named by FAKE_MCA_LOG.
"""

import json
import os
import secrets
import signal
import string
import subprocess
import sys
import time

FEATURES = ["activity", "bare", "bash-allow", "bash-deny", "claude-compat", "compact-at", "fallback-model",
            "include-partial-messages", "include-patch", "json", "json-schema", "keep-incomplete",
            "plan-bash", "recover-length", "sandbox", "scrub-env", "session-id", "stream-json", "title"]
LOGGED_ENV = ("ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
              "CLAUDE_CODE_MESSAGING_TOKEN", "MCA_SESSION_ID", "MCA_SESSION_FILE", "MCA_CLAUDE_COMPAT",
              "MCA_NO_SESSION", "MCA_CREW_DEPTH", "MCA_DATA_DIR", "MCA_COMPACT_AT", "CODEX_THREAD_ID")


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def flags(argv, name):
    return [argv[i + 1] for i, part in enumerate(argv[:-1]) if part == name]


def new_id():
    return "ses_" + secrets.token_hex(6) + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(14))


def info():
    if os.environ.get("FAKE_MCA_INFO_FAIL"):
        print("unknown command info", file=sys.stderr)
        return 1
    features = os.environ.get("FAKE_MCA_FEATURES")
    keys = not os.environ.get("FAKE_MCA_NO_KEYS")
    model = lambda id_, efforts, default="auto", vision=None: {  # noqa: E731
        "id": id_, "efforts": efforts, "default_effort": default, "vision": vision,
        "context_window": None, "max_output": None}
    print(json.dumps({
        "schema": 1, "version": "0.1 fake", "config_path": "/etc/mca/config.json", "data_dir": "/tmp/mca-data",
        "default_provider": "openrouter", "default_model": "glm-flash", "default_effort": "auto",
        "favorite_models": [],
        "headless": {"schema": 1, "features": features.split(",") if features is not None else FEATURES,
                     "sandbox_backend": None if os.environ.get("FAKE_MCA_NO_SANDBOX") else "sandbox-exec"},
        "providers": {
            "openrouter": {"id": "openrouter", "name": "OpenRouter", "api_key_env": "OPENROUTER_API_KEY",
                           "has_key": keys and not os.environ.get("FAKE_MCA_DEFAULT_NO_KEY"),
                           "currency": "USD", "default_model": "glm-flash", "efforts": ["auto", "low", "medium", "high"],
                           "default_effort": "auto", "upstream_routing": True,
                           "models": {"glm-flash": model("z-ai/glm-flash", ["auto", "low", "high", "max"]),
                                      "deepseek-flash": model("deepseek/deepseek-flash", ["auto", "low", "high", "max"])}},
            "deepseek": {"id": "deepseek", "name": "DeepSeek", "api_key_env": "DEEPSEEK_API_KEY", "has_key": keys,
                         "currency": "USD", "default_model": "deepseek-chat", "efforts": ["low", "high", "max"],
                         "default_effort": "high", "upstream_routing": False,
                         "models": {"deepseek-chat": model("deepseek-chat", ["low", "high", "max"], "high")}},
            "sarvam": {"id": "sarvam", "name": "Sarvam", "api_key_env": "SARVAM_API_KEY", "has_key": keys,
                       "currency": "INR", "default_model": "sarvam-m", "efforts": ["auto"], "default_effort": "auto",
                       "upstream_routing": False,
                       "models": {"sarvam-m": model("sarvam-m", ["none", "low", "high"], "high", vision=False)}},
        },
        "web": {"search_ready": True, "fetch_ready": True},
    }))
    return 0


def main():
    argv = sys.argv[1:]
    if argv[:1] in (["--version"], ["-v"]):
        print("mca 0.1 fake")
        return 0
    if argv[:2] == ["info", "--json"]:
        return info()
    if argv[:2] == ["sessions", "new-id"]:
        print(new_id())
        return 0
    if argv[:1] != ["run"]:
        print("unexpected command", argv, file=sys.stderr)
        return 1

    scenario = os.environ.get("FAKE_MCA_SCENARIO", "success")
    stdin = sys.stdin.read()
    with open(os.environ["FAKE_MCA_LOG"], "a") as log:
        log.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "stdin": stdin,
                              "pid": os.getpid(), "pgid": os.getpgrp(),
                              "env": {name: os.environ.get(name) for name in LOGGED_ENV}}) + "\n")
    session_id = flag(argv, "--session-id") or flag(argv, "-r")
    if "--fork" in argv:
        session_id = new_id()

    def result(stop_reason="done", exit_code=0, report=None, **extra):
        payload = {
            "type": "result", "t": "2026-12-06T00:00:00.000Z", "schema": 1, "stop_reason": stop_reason,
            "exit_code": exit_code, "answer": json.dumps(report) if report else "", "error": None,
            "session_id": session_id, "session_file": f"/tmp/mca-data/sessions/x/{session_id}.jsonl",
            "provider": flag(argv, "--provider") or "openrouter",
            "model": flag(argv, "--model") or "z-ai/glm-flash", "effort": flag(argv, "--effort") or "auto",
            "upstream": "FakeCloud", "upstreams": ["FakeCloud"], "context_hash": "0123456789abcdef",
            "context_hashes": ["0123456789abcdef"], "turns": 3, "tool_calls": 4, "duration_ms": 1200,
            "kept_incomplete": False, "compactions": {"mask": 0, "summary": 0, "failed": 0},
            "changes": None, "permission_denials": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            "cost": {"run": float(os.environ.get("FAKE_MCA_COST", "0.012")), "session": 0.05, "currency": "USD",
                     "complete": True, "pending": 0, "unknown": 0, "estimated": False},
            "context": {"tokens": 100, "window": 1000, "percent": 10.0, "window_source": "catalog"},
            "mca_version": "0.1 fake", "structured_output": report,
        }
        if "--include-activity" in argv:
            payload["activity"] = json.loads(os.environ["FAKE_MCA_ACTIVITY"]) if os.environ.get("FAKE_MCA_ACTIVITY") else {
                "commands": [{"command": "pytest -q", "exit_code": 0, "timed_out": False, "timeout_s": 60, "ok": True}],
                "reads": [{"path": "README.md", "lines": [[1, 1]]}], "searches": [], "writes": [], "web": [],
                "dropped": {"commands": 0, "reads": 0, "searches": 0, "writes": 0, "web": 0}}
        payload.update(extra)
        print(json.dumps(payload))
        return exit_code

    if scenario == "sleep":
        time.sleep(60)
        return 0
    if scenario == "term_result":
        def on_term(signum, frame):
            result("interrupted", 143, None, error="stopped by SIGTERM", kept_incomplete=True)
            sys.stdout.flush()
            os._exit(143)
        signal.signal(signal.SIGTERM, on_term)
        time.sleep(60)
        return 0
    if scenario == "descendant":
        marker = os.environ["FAKE_MCA_LOG"] + ".descendant"
        code = ("import os,signal,time; "
                "signal.signal(signal.SIGINT,signal.SIG_IGN); "
                "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                f"open({marker!r},'w').write(str(os.getpid())); "
                "time.sleep(60)")
        subprocess.Popen([sys.executable, "-c", code])
        while not os.path.exists(marker):
            time.sleep(.01)
    if scenario == "garbage":
        print("not json")
        print("[mca] something went wrong", file=sys.stderr)
        return 1
    if scenario == "edit":
        with open("crew-was-here.txt", "w") as fh:
            fh.write("hello from the fake mca\n")
    if scenario in ("tracked_edit", "commit"):
        with open("README.md", "w") as fh:
            fh.write("modified by the fake worker\n")
        if scenario == "commit":
            subprocess.run(["git", "add", "README.md"], check=True)
            subprocess.run(["git", "-c", "user.name=Fake", "-c", "user.email=fake@example.com",
                            "-c", "commit.gpgsign=false", "commit", "-qm", "unexpected commit"], check=True)

    report = {
        "status": "complete", "summary": "Did the thing.", "findings": [],
        "changed_files": ["crew-was-here.txt"] if scenario == "edit" else [],
        "checks": [{"command": "pytest -q", "status": "passed"}], "open_issues": [],
    }
    extra = {"permission_denials": [{"tool_name": "bash", "tool_use_id": "t1",
                                     "tool_input": {"command": "git push origin main"},
                                     "reason": 'Bash command denied by rule "git push *".', "rule": "git push *"}]}
    if scenario == "edit":
        extra["changes"] = {"head_before": "abc", "head_after": "abc", "patch_file": "/tmp/blob", "patch_bytes": 30,
                            "patch_truncated": False, "files_changed": [], "untracked": ["crew-was-here.txt"],
                            "patch": "diff --git a/crew-was-here.txt b/crew-was-here.txt\n+hello\n"}
    if scenario == "provider_error":
        return result("provider_error", 1, None, error="429 rate limited after 4 retries")
    if scenario == "session_busy":
        return result("session_busy", 1, None, error="session is open in another mca")
    if scenario == "structured_failed":
        return result("structured_output_failed", 1, None, error="no valid structured_output")
    if scenario == "budget_stop":
        return result("max_turns", 0, report, **extra)
    if scenario == "fallback":
        extra["fallback"] = {"turn": 2, "from_provider": "openrouter", "from_model": "z-ai/glm-flash",
                             "to_provider": "openrouter", "to_model": "deepseek/deepseek-flash", "reason": "503"}
    if scenario == "inr_cost":
        extra["cost"] = {"run": 1.5, "session": 3.0, "currency": "INR", "complete": True, "pending": 0,
                         "unknown": 0, "estimated": False}
    if scenario == "missing_report":
        report = None
    if scenario == "invalid_report":
        report = {"status": "complete"}
    if scenario == "invalid_nested_report":
        report["findings"] = [{"severity": "high", "title": "bad", "detail": "bad", "line": True}]
    return result("done", 0, report, **extra)


if __name__ == "__main__":
    sys.exit(main())
