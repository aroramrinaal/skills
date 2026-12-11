"""Stand-in for the `mca` CLI, so relay tests never call a model.

FAKE_MCA_SCENARIO picks what `mca run` does: success (default), edit, tracked_edit, commit,
budget_stop, provider_error, session_busy, structured_failed, fallback, inr_cost, garbage, sleep,
term_result (sleeps, prints an interrupted result on SIGTERM), descendant, missing_report,
invalid_report, invalid_nested_report.
FAKE_MCA_CONTEXT is the result's context size in tokens (default 100), or `none` to leave it out.
With --include-activity the result carries a ledger: FAKE_MCA_ACTIVITY (JSON) or one where the
report's `pytest -q` check ran and passed and README.md line 1 was read. FAKE_MCA_FINDINGS (JSON) is the
report's findings.
Sessions are remembered next to FAKE_MCA_LOG, so -r and --fork pick their model and effort as mca does:
without --provider or --model a fork keeps the session's own and ignores --effort, and after a fallback
a session goes back to the model it began with. FAKE_MCA_DEFAULT_PROVIDER changes the config's default.
`info --json` follows FAKE_MCA_FEATURES (comma list), FAKE_MCA_NO_KEYS, FAKE_MCA_DEFAULT_NO_KEY,
FAKE_MCA_NO_SANDBOX and FAKE_MCA_INFO_FAIL; its config_path is --config, else FAKE_MCA_CONFIG_PATH.
`sessions messages --json ID [WHICH]` serves FAKE_MCA_CHAT (a JSON list of full messages): an outline without
WHICH, else the picked messages, with exit 1 if a picked response isn't done. Without FAKE_MCA_CHAT the session is
unknown: exit 1 and only stderr, as for a number out of range. FAKE_MCA_MESSAGES_SCHEMA changes its schema number.
These calls are logged (argv and MCA_DATA_DIR) to FAKE_MCA_LOG + ".messages", apart from the runs.
`run` refuses a --title or --tag that mca would. Each run appends its argv, cwd, stdin and selected
environment to the JSON-lines file named by FAKE_MCA_LOG.
"""

import json
import os
import re
import secrets
import signal
import string
import subprocess
import sys
import time

FEATURES = ["activity", "bare", "bash-allow", "bash-deny", "claude-compat", "compact-at", "fallback-model",
            "include-partial-messages", "include-patch", "json", "json-schema", "keep-incomplete",
            "deny-read", "no-web", "plan-bash", "recover-length", "sandbox", "scrub-env", "session-id", "session-messages", "stream-json", "tags",
            "title", "trace-context", "write-scope"]
LOGGED_ENV = ("ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
              "CLAUDE_CODE_MESSAGING_TOKEN", "MCA_SESSION_ID", "MCA_SESSION_FILE", "MCA_CLAUDE_COMPAT",
              "MCA_NO_SESSION", "MCA_CREW_DEPTH", "MCA_DATA_DIR", "MCA_COMPACT_AT", "MCA_PARENT_SESSION_ID", "CODEX_THREAD_ID")


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def flags(argv, name):
    return [argv[i + 1] for i, part in enumerate(argv[:-1]) if part == name]


def new_id():
    return "ses_" + secrets.token_hex(6) + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(14))


def catalog():
    keys = not os.environ.get("FAKE_MCA_NO_KEYS")
    model = lambda id_, efforts, default="auto", vision=None, window=None: {  # noqa: E731
        "id": id_, "efforts": efforts, "default_effort": default, "vision": vision,
        "context_window": window, "max_output": None}
    return {
        "openrouter": {"id": "openrouter", "name": "OpenRouter", "api_key_env": "OPENROUTER_API_KEY",
                       "has_key": keys and not os.environ.get("FAKE_MCA_DEFAULT_NO_KEY"),
                       "currency": "USD", "default_model": "glm-flash", "efforts": ["auto", "low", "medium", "high"],
                       "default_effort": "auto", "upstream_routing": True,
                       "models": {"glm-flash": model("z-ai/glm-flash", ["auto", "low", "high", "max"], window=1_000_000),
                                  "deepseek-flash": model("deepseek/deepseek-flash", ["auto", "low", "high", "max"])}},
        "deepseek": {"id": "deepseek", "name": "DeepSeek", "api_key_env": "DEEPSEEK_API_KEY", "has_key": keys,
                     "currency": "USD", "default_model": "deepseek-chat", "efforts": ["low", "high", "max"],
                     "default_effort": "high", "upstream_routing": False,
                     "models": {"deepseek-chat": model("deepseek-chat", ["low", "high", "max"], "high", window=128_000)}},
        "sarvam": {"id": "sarvam", "name": "Sarvam", "api_key_env": "SARVAM_API_KEY", "has_key": keys,
                   "currency": "INR", "default_model": "sarvam-m", "efforts": ["auto"], "default_effort": "auto",
                   "upstream_routing": False,
                   "models": {"sarvam-m": model("sarvam-m", ["none", "low", "high"], "high", vision=False,
                                                window=160_000)}},
    }


def default_provider():
    return os.environ.get("FAKE_MCA_DEFAULT_PROVIDER", "openrouter")


def info(argv):
    if os.environ.get("FAKE_MCA_INFO_FAIL"):
        print("unknown command info", file=sys.stderr)
        return 1
    features = os.environ.get("FAKE_MCA_FEATURES")
    providers = catalog()
    default = providers[default_provider()]
    print(json.dumps({
        "schema": 1, "version": "0.1 fake",
        "config_path": flag(argv, "--config") or os.environ.get("FAKE_MCA_CONFIG_PATH", "/nonexistent/mca/config.json"),
        "data_dir": "/tmp/mca-data",
        "default_provider": default["id"], "default_model": default["default_model"],
        "default_effort": default["default_effort"], "favorite_models": [],
        "headless": {"schema": 1, "features": features.split(",") if features is not None else FEATURES,
                     "sandbox_backend": None if os.environ.get("FAKE_MCA_NO_SANDBOX") else "sandbox-exec"},
        "providers": providers,
        "web": {"search_ready": True, "fetch_ready": True},
    }))
    return 0


def check_labels(argv):
    """mca's limits on --title and --tag."""
    title, tags = flag(argv, "--title"), flags(argv, "--tag")
    if title is not None and not 0 < len(title) <= 100:
        sys.exit("--title can be at most 100 characters.")
    for tag in tags:
        key, sep, value = tag.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", key):
            sys.exit(f"--tag key {key!r} is invalid.")
        if len(value) > 256 or re.search(r"[\x00-\x1f\x7f]", value):
            sys.exit(f"--tag {key} must be at most 256 printable characters.")
    if len({tag.partition("=")[0] for tag in tags}) > 32:
        sys.exit("--tag takes at most 32 labels.")


def choose(provider, selection):
    """mca's chooseModel: an alias, a configured id, or any other id with the provider's efforts."""
    models = provider["models"]
    entry = models.get(selection) or next((m for m in models.values() if m["id"] == selection), None)
    return entry or {"id": selection, "efforts": provider["efforts"], "default_effort": provider["default_effort"]}


def parse_model(argv):
    """The provider id, model and effort the flags name, checked as mca's argument parser does."""
    providers = catalog()
    named, selection = flag(argv, "--provider"), flag(argv, "--model")
    head, _, tail = (selection or "").partition("/")
    if head in providers and tail in providers[head]["models"]:
        if named not in (None, head):
            sys.exit(f"--model {selection} belongs to {head}, not --provider {named}.")
        named, selection = head, tail
    provider = providers[named or default_provider()]
    model = choose(provider, selection or provider["default_model"])
    effort = flag(argv, "--effort") or model["default_effort"]
    if effort not in model["efforts"]:
        sys.exit(f"--effort must be one of: {', '.join(model['efforts'])}.")
    return provider["id"], model["id"], effort


def session_path(session_id):
    folder = os.environ["FAKE_MCA_LOG"] + ".sessions"
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, session_id + ".json")


def save_session(session_id, provider, model, effort):
    with open(session_path(session_id), "w") as fh:
        json.dump([provider, model, effort], fh)


def load_session(session_id):
    try:
        with open(session_path(session_id)) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return ["openrouter", "z-ai/glm-flash", "auto"]  # a session the relay didn't start


def pick(which, total):
    """The message numbers a selector names: 5, last, last-1, 2..4, 3..last, 1,5 or all."""
    def number(text):
        match = re.fullmatch(r"last(?:-(\d+))?|(\d+)", text)
        if not match:
            sys.exit(f"Bad message selector {which!r}.")
        value = int(match[2]) if match[2] else total - int(match[1] or 0)
        if not 1 <= value <= total:
            sys.exit(f"Message {text} is out of range: the session has {total} messages.")
        return value

    if which == "all":
        return list(range(1, total + 1))
    numbers = []
    for part in which.split(","):
        first, _, end = part.partition("..")
        numbers += range(number(first), number(end or first) + 1)
    return numbers


def outline(message):
    content = message.get("structured_output")
    text = json.dumps(content) if content is not None else message["text"] or ""
    kept = {key: value for key, value in message.items() if key not in ("text", "steers", "structured_output")}
    return {**kept, "chars": len(text), "preview": text[:80]}


def sessions_messages(argv):
    with open(os.environ["FAKE_MCA_LOG"] + ".messages", "a") as log:
        log.write(json.dumps({"argv": argv, "env": {"MCA_DATA_DIR": os.environ.get("MCA_DATA_DIR")}}) + "\n")
    session_id, which = argv[3], argv[4] if len(argv) > 4 else None
    if not os.environ.get("FAKE_MCA_CHAT"):
        sys.exit(f"No session {session_id}.")
    chat = json.loads(os.environ["FAKE_MCA_CHAT"])
    chosen = [outline(m) for m in chat] if which is None else [chat[n - 1] for n in pick(which, len(chat))]
    print(json.dumps({"schema": int(os.environ.get("FAKE_MCA_MESSAGES_SCHEMA", "1")), "session_id": session_id,
                      "total": len(chat), "messages": chosen}))
    return 1 if which is not None and any(m.get("status", "done") != "done" for m in chosen) else 0


def main():
    argv = sys.argv[1:]
    if argv[:1] in (["--version"], ["-v"]):
        print("mca 0.1 fake")
        return 0
    if argv[:2] == ["info", "--json"]:
        return info(argv)
    if argv[:2] == ["sessions", "new-id"]:
        print(new_id())
        return 0
    if argv[:3] == ["sessions", "messages", "--json"] and len(argv) in (4, 5):
        return sessions_messages(argv)
    if argv[:1] != ["run"]:
        print("unexpected command", argv, file=sys.stderr)
        return 1

    check_labels(argv)
    scenario = os.environ.get("FAKE_MCA_SCENARIO", "success")
    stdin = sys.stdin.read()
    with open(os.environ["FAKE_MCA_LOG"], "a") as log:
        log.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "stdin": stdin,
                              "pid": os.getpid(), "pgid": os.getpgrp(),
                              "env": {name: os.environ.get(name) for name in LOGGED_ENV}}) + "\n")
    session_id = flag(argv, "--session-id") or flag(argv, "-r")
    if "--fork" in argv:
        session_id = new_id()

    context = os.environ.get("FAKE_MCA_CONTEXT", "100")

    provider, model, effort = parse_model(argv)
    if "-r" in argv and not ("--fork" in argv and ("--provider" in argv or "--model" in argv)):
        provider, model, saved = load_session(flag(argv, "-r"))
        entry = choose(catalog()[provider], model)
        effort = saved if saved in entry["efforts"] else entry["default_effort"]
    save_session(session_id, provider, model, effort)
    fallback = None
    if scenario == "fallback":
        fallback = {"turn": 2, "from_provider": provider, "from_model": model,
                    "to_provider": "openrouter", "to_model": "deepseek/deepseek-flash", "reason": "503"}
        # The session keeps the model it began with, but takes on the fallback's effort.
        save_session(session_id, provider, model, "auto")
        provider, model, effort = "openrouter", "deepseek/deepseek-flash", "auto"

    def result(stop_reason="done", exit_code=0, report=None, **extra):
        payload = {
            "type": "result", "t": "2026-12-06T00:00:00.000Z", "schema": 1, "stop_reason": stop_reason,
            "exit_code": exit_code, "answer": json.dumps(report) if report else "", "error": None,
            "session_id": session_id, "session_file": f"/tmp/mca-data/sessions/x/{session_id}.jsonl",
            "provider": provider, "model": model, "effort": effort,
            "upstream": "FakeCloud", "upstreams": ["FakeCloud"], "context_hash": "0123456789abcdef",
            "context_hashes": ["0123456789abcdef"], "turns": 3, "tool_calls": 4, "duration_ms": 1200,
            "kept_incomplete": False, "compactions": {"mask": 0, "summary": 0, "failed": 0},
            "changes": None, "permission_denials": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            "cost": {"run": float(os.environ.get("FAKE_MCA_COST", "0.012")), "session": 0.05, "currency": "USD",
                     "complete": True, "pending": 0, "unknown": 0, "estimated": False},
            "context": None if context == "none" else {"tokens": int(context), "window": 1000000, "percent": 10.0,
                                                       "window_source": "catalog"},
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
        "status": "complete", "summary": "Did the thing.", "findings": json.loads(os.environ.get("FAKE_MCA_FINDINGS", "[]")),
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
    if fallback:
        extra["fallback"] = fallback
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
