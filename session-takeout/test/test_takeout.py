"""Tests for session-takeout: per-agent parsing, detection, redaction, and folder layout.

Every test builds tiny synthetic chats inside a temporary HOME, so nothing on the
real machine is read or written.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_PKG = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_PKG / "skills" / "session-takeout"
TAKEOUT = SKILL_DIR / "scripts" / "takeout.py"

spec = importlib.util.spec_from_file_location("takeout", TAKEOUT)
takeout = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules["takeout"] = takeout
spec.loader.exec_module(takeout)

SCRUB_ENV = {
    "CLAUDECODE", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_DATA_HOME", "OPENCODE", "OPENCODE_PID", "MCA_DATA_DIR",
    "PI_CODING_AGENT_DIR", "PI_CODING_AGENT_SESSION_DIR", "ANTIGRAVITY_DATA_DIR", "ANTIGRAVITY_PROJECT_ID",
} | {v for vars_ in takeout.SESSION_ENV.values() for v in vars_}

FAKE_SECRET = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
TS = 1796100000  # 2026-12-01 UTC


# --------------------------------------------------------------------------- fixture builders


def write_jsonl(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def claude_fixture(home: Path, sid: str, title: str, cwd: str = "/work/proj", extra_text: str = "") -> Path:
    folder = home / ".claude" / "projects" / "-work-proj"
    return write_jsonl(
        folder / f"{sid}.jsonl",
        [
            {"type": "user", "isMeta": True, "cwd": cwd, "message": {"role": "user", "content": "Base directory for this skill: x"}},
            {
                "type": "user", "cwd": cwd, "timestamp": "2026-11-30T10:00:00.000Z",
                "message": {"role": "user", "content": [{"type": "text", "text": "<system-reminder>hidden</system-reminder>\nPlease list the files. " + extra_text}]},
            },
            {
                "type": "assistant", "cwd": cwd, "timestamp": "2026-11-30T10:00:05.000Z", "gitBranch": "main", "version": "2.1.0",
                "message": {"id": "m1", "role": "assistant", "model": "claude-opus-5-5", "content": [{"type": "thinking", "thinking": "Let me look."}]},
            },
            {
                "type": "assistant", "cwd": cwd, "timestamp": "2026-11-30T10:00:06.000Z",
                "message": {"id": "m1", "role": "assistant", "content": [{"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "ls"}}]},
            },
            {
                "type": "user", "cwd": cwd, "timestamp": "2026-11-30T10:00:07.000Z",
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu1", "content": f"a.py\nOPENAI_API_KEY={FAKE_SECRET}"}]},
            },
            {
                "type": "assistant", "cwd": cwd, "timestamp": "2026-11-30T10:00:09.000Z",
                "message": {"id": "m2", "role": "assistant", "content": [{"type": "text", "text": "There is one file: a.py."}]},
            },
            {"type": "custom-title", "customTitle": title, "sessionId": sid},
        ],
    )


CODEX_ID = "01a21b37-b17d-77d1-9a09-7860ba3530b1"


def codex_fixture(home: Path) -> Path:
    path = home / ".codex" / "sessions" / "2026" / "11" / "30" / f"rollout-2026-11-30T10-00-00-{CODEX_ID}.jsonl"
    write_jsonl(home / ".codex" / "session_index.jsonl", [{"id": CODEX_ID, "thread_name": "Add a provider", "updated_at": "x"}])

    def item(payload: dict, ts: str = "2026-11-30T10:00:01.000Z") -> dict:
        return {"timestamp": ts, "type": "response_item", "payload": payload}

    return write_jsonl(
        path,
        [
            {"timestamp": "2026-11-30T10:00:00.000Z", "type": "session_meta", "payload": {
                "id": CODEX_ID, "timestamp": "2026-11-30T10:00:00.000Z", "cwd": "/work/codex", "cli_version": "0.171.0",
                "git": {"branch": "feat/x"}}},
            {"timestamp": "2026-11-30T10:00:00.500Z", "type": "turn_context", "payload": {"model": "gpt-6"}},
            item({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "You are Codex."}]}),
            item({"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions for /work\nbe nice"}]}),
            item({"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>\n<cwd>/work</cwd>\n</environment_context>"}]}),
            item({"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Add the Tencent provider."}]}),
            item({"type": "reasoning", "summary": [{"type": "summary_text", "text": "Need to inspect config."}], "encrypted_content": "zzz"}),
            item({"type": "function_call", "name": "exec_command", "arguments": json.dumps({"cmd": "cat config.json"}), "call_id": "c1"}),
            item({"type": "function_call_output", "call_id": "c1", "output": json.dumps({"output": "{\"providers\": []}", "metadata": {"exit_code": 0}})}),
            item({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Added the provider."}]}),
        ],
    )


def opencode_fixture(home: Path, keep_open: bool = False) -> sqlite3.Connection | None:
    root = home / ".local" / "share" / "opencode"
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / "opencode.db")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.executescript(
        """
        CREATE TABLE session (id TEXT PRIMARY KEY, title TEXT, directory TEXT, parent_id TEXT, time_created INTEGER, time_updated INTEGER);
        CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT);
        CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, time_created INTEGER, data TEXT);
        """
    )
    ms = TS * 1000
    conn.execute("INSERT INTO session VALUES ('ses_1','Sarvam plan','/work/oc',NULL,?,?)", (ms, ms + 9000))
    conn.execute("INSERT INTO session VALUES ('ses_child','task','/work/oc','ses_1',?,?)", (ms, ms))
    rows = [
        ("msg_1", ms, {"role": "user", "time": {"created": ms}}, [
            {"type": "text", "text": "Plan the Sarvam integration."},
            {"type": "text", "text": "Called the Read tool", "synthetic": True},
        ]),
        ("msg_2", ms + 1000, {"role": "assistant", "time": {"created": ms + 1000}, "modelID": "glm-5", "providerID": "zai"}, [
            {"type": "reasoning", "text": "Read the docs first."},
            {"type": "tool", "tool": "read", "callID": "call_1", "state": {"status": "completed", "input": {"filePath": "README.md"}, "output": "# Readme"}},
            {"type": "tool", "tool": "bash", "callID": "call_2", "state": {"status": "error", "input": {"command": "false"}, "error": "exit 1"}},
            {"type": "text", "text": "Here is the plan."},
        ]),
    ]
    for mid, t, info, parts in rows:
        conn.execute("INSERT INTO message VALUES (?,?,?,?)", (mid, "ses_1", t, json.dumps(info)))
        for n, part in enumerate(parts):
            conn.execute("INSERT INTO part VALUES (?,?,?,?,?)", (f"prt_{mid}_{n}", mid, "ses_1", t + n, json.dumps(part)))
    conn.commit()
    if keep_open:
        return conn  # rows stay in the -wal file until this connection closes
    conn.close()
    return None


def pb_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb(field: int, value: bytes | str | int) -> bytes:
    if isinstance(value, int):
        return pb_varint(field << 3) + pb_varint(value)
    data = value.encode() if isinstance(value, str) else value
    return pb_varint((field << 3) | 2) + pb_varint(len(data)) + data


AG_ID = "8e4bbd87-d041-4691-ac60-36b0cc636e5d"


def antigravity_fixture(home: Path) -> None:
    root = home / ".gemini" / "antigravity"
    (root / "conversations").mkdir(parents=True)
    ts = lambda s: pb(5, pb(1, pb(1, TS + s)))  # noqa: E731
    steps = [
        (0, 14, ts(0) + pb(19, pb(2, "Draft an X post for the launch."))),
        (1, 15, ts(5) + pb(20, pb(3, "Planning the post.") + pb(1, "Drafting now."))),
        (2, 132, pb(5, pb(1, pb(1, TS + 6)) + pb(4, pb(1, "call_1") + pb(2, "run_command") + pb(3, '{"CommandLine":"ls"}')))
            + pb(140, pb(2, pb(1, "Command output:\nposter.png")))),
        (3, 101, ts(7) + pb(114, pb(1, "[Message] sub-agent finished"))),
        (4, 15, ts(9) + pb(20, pb(1, "Here is your post."))),
    ]
    conn = sqlite3.connect(root / "conversations" / f"{AG_ID}.db")
    conn.execute("CREATE TABLE steps (idx INTEGER PRIMARY KEY, step_type INTEGER, status INTEGER, step_payload BLOB)")
    conn.executemany("INSERT INTO steps VALUES (?,?,3,?)", steps)
    conn.commit()
    conn.close()
    conn = sqlite3.connect(root / "conversation_summaries.db")
    conn.execute(
        "CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, "
        "workspace_uris TEXT, last_modified_time TEXT, parent_conversation_id TEXT, raw_summary BLOB)"
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,NULL)",
        (AG_ID, "Launch post", "Draft an X post", json.dumps(["file:///work/ag"]), "2026-11-30 10:05:00+00:00", ""),
    )
    conn.commit()
    conn.close()
    (root / "brain" / AG_ID).mkdir(parents=True)
    (root / "brain" / AG_ID / "task.md").write_text("- [x] draft\n", encoding="utf-8")


PI_ID = "0b3f1c2e-1111-4222-8333-944455556666"


def pi_fixture(home: Path, cwd: str = "/work/pi") -> Path:
    folder = home / ".pi" / "agent" / "sessions" / ("--" + cwd.strip("/").replace("/", "-") + "--")
    entry = lambda i, p, t, **kw: {"type": t, "id": i, "parentId": p, "timestamp": "2026-11-30T10:00:00Z", **kw}  # noqa: E731
    user = lambda text: {"role": "user", "content": text, "timestamp": 1}  # noqa: E731
    return write_jsonl(
        folder / f"2026-11-30T10-00-00-000Z_{PI_ID}.jsonl",
        [
            {"type": "session", "version": 3, "id": PI_ID, "timestamp": "2026-11-30T10:00:00Z", "cwd": cwd},
            entry("a1", None, "message", message=user("Refactor the parser.")),
            entry("a2", "a1", "message", message={"role": "assistant", "content": [
                {"type": "text", "text": "Abandoned approach."}]}),
            entry("b2", "a1", "message", message={"role": "assistant", "content": [
                {"type": "thinking", "thinking": "Use a table."},
                {"type": "toolCall", "id": "t1", "name": "read", "arguments": {"path": "parser.py"}}]}),
            entry("b3", "b2", "message", message={"role": "toolResult", "toolCallId": "t1", "toolName": "read",
                                                  "content": [{"type": "text", "text": "def parse(): ..."}], "isError": False}),
            entry("b4", "b3", "model_change", provider="anthropic", modelId="claude-opus-5-5"),
            entry("b5", "b4", "message", message={"role": "assistant", "content": [{"type": "text", "text": "Refactored with a table."}]}),
            entry("b6", "b5", "session_info", name="Parser refactor"),
        ],
    )


MCA_ID = "ses_fe5dd48361112bz3qxd9LM91h5"


def mca_fixture(home: Path, cwd: str = "/work/mca") -> Path:
    root = home / ".local" / "share" / "mca"
    (root / "blobs").mkdir(parents=True)
    (root / "blobs" / "abc123").write_text("long tool output from a blob", encoding="utf-8")
    write_jsonl(root / "index.jsonl", [
        {"id": MCA_ID, "cwd": cwd, "title": "Old title", "updated": "2026-11-30T08:00:00Z"},
        {"id": MCA_ID, "cwd": cwd, "title": "PR title and description", "updated": "2026-11-30T08:06:00Z"},
    ])
    line = lambda seq, kind, **kw: {"v": 1, "seq": seq, "t": "2026-11-30T08:05:17.000Z", "type": kind, **kw}  # noqa: E731
    call = lambda cid, name, args: {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}  # noqa: E731
    return write_jsonl(root / "sessions" / "mca-abc" / f"{MCA_ID}.jsonl", [
        line(1, "session", id=MCA_ID, cwd=cwd, git={"branch": "mri/x"}, mca="0.9.0", provider="sarvam", model="flash"),
        line(2, "prompt", text="Update the PR description.", mode="build"),
        line(3, "message", message={"role": "user", "content": "Update the PR description. <expanded mentions>"}),
        line(4, "request", provider="sarvam", model="flash", joined=True, message={
            "role": "assistant", "content": "Checking the branch.", "reasoning": "Start with git status.",
            "tool_calls": [call("c1", "git_status", {"include": "publish"}), call("c2", "bash", {"command": "false"})]}),
        line(5, "message", message={"role": "tool", "tool_call_id": "c1", "content": {"blob": "abc123", "bytes": 40000}}),
        line(6, "tool", callId="c1", name="git_status", ok=True),
        line(7, "message", message={"role": "tool", "tool_call_id": "c2", "content": "exit 1"}),
        line(8, "tool", callId="c2", name="bash", ok=False),
        line(9, "title", title="PR title and description", source="model"),
        line(10, "request", provider="sarvam", model="flash", joined=True, message={"role": "assistant", "content": "Updated the PR."}),
        line(11, "task_end", status="done"),
    ])


MCA_RICH_ID = "ses_fe5dc05834c406PhqGKmRoJ21W"


def mca_rich_fixture(home: Path, cwd: str = "/work/mca") -> Path:
    """A plan-then-build mca chat with the lines the basic fixture lacks: runtime notice, permission,
    user-started skill, mode switch, compaction, costs (one replaced by late_cost), and a task patch."""
    root = home / ".local" / "share" / "mca"
    (root / "blobs").mkdir(parents=True)
    (root / "blobs" / "patch1").write_text(
        "diff --git a/src/a.ts b/src/a.ts\n--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/docs/b.md b/docs/b.md\n", encoding="utf-8",
    )
    line = lambda seq, kind, **kw: {"v": 1, "seq": seq, "t": "2026-12-04T06:04:50.000Z", "type": kind, **kw}  # noqa: E731
    call = lambda cid, name, args: {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}  # noqa: E731
    usage = {"promptTokens": 100, "completionTokens": 10, "cachedTokens": 50, "reasoningTokens": 5}
    return write_jsonl(root / "sessions" / "mca-rich" / f"{MCA_RICH_ID}.jsonl", [
        line(1, "session", id=MCA_RICH_ID, cwd=cwd, mode="plan", mca={"version": "0.1 dev"},
             git={"branch": "feat/x", "remote": "github.com/o/r"}, provider="fireworks", model={"id": "kimi"}),
        line(2, "prompt", text="Compare with https://code.claude.com/docs/en/headless please.", mode="plan", head="aaa111"),
        line(3, "instructions", trigger="start", files=[{"path": "AGENTS.md", "scope": ".", "bytes": 1, "sha256": "x"}]),
        line(4, "request", turn=1, provider="fireworks", model="kimi", responseId="r1", cost=0.10, usage=usage, message={
            "role": "assistant", "content": None, "tool_calls": [
                call("w1", "web_fetch", {"url": "https://code.claude.com/docs/en/cli-reference", "fresh": True}),
                call("g1", "github", {"view": "diff", "number": 22, "path": "src/cli.ts"}),
                call("r1c", "read", {"path": "/outside/notes.txt"}),
            ]}),
        line(5, "message", message={"role": "tool", "tool_call_id": "w1", "content": "docs page"}),
        line(6, "message", message={"role": "tool", "tool_call_id": "g1", "content": "diff text"}),
        line(7, "permission", tool="read", resource="/outside/notes.txt", decision="once"),
        line(8, "message", message={"role": "tool", "tool_call_id": "r1c", "content": "notes"}),
        line(9, "request", turn=2, provider="fireworks", model="kimi", responseId="r2", cost=0.20, usage=usage,
             notice="MCA runtime notice. The 32-call tool budget has 1 remaining.", toolChoice="none", message={
                 "role": "assistant",
                 "content": "# Findings\n\n## Gaps\n\n```bash\n# not a heading\n```\n\nSee PR."}),
        line(10, "late_cost", responseId="r2", cost=0.25),
        line(11, "task_end", status="done", turns=2, tools=3, durationMs=10, head="aaa111"),
        line(12, "title", title="Headless parity", source="model", cost=0.01),
        line(13, "prompt", text="/skill session-takeout dump it", mode="build", head="aaa111"),
        line(14, "instructions", trigger="user", files=[
            {"path": "/home/u/.agents/skills/session-takeout/SKILL.md", "scope": "user", "bytes": 1, "sha256": "y"}]),
        line(15, "compaction", turn=1, stage="summary", used=900, window=1000, kept=2,
             message={"role": "user", "content": "Checkpoint: we compared the docs."},
             requests=[{"provider": "fireworks", "model": "kimi", "effort": "max", "finishReason": "stop", "cost": 0.05, "usage": usage}]),
        line(16, "request", turn=1, provider="fireworks", model="kimi", responseId="r3", cost=0.30, usage=usage, message={
            "role": "assistant", "content": "Exporting.", "tool_calls": [
                call("e1", "edit", {"path": "src/c.ts", "old": "a", "new": "b"}),
                call("e2", "write", {"path": "src/failed.ts", "content": "x"}),
            ]}),
        line(17, "message", message={"role": "tool", "tool_call_id": "e1", "content": "ok"}),
        line(18, "tool", callId="e1", name="edit", ok=True),
        line(19, "message", message={"role": "tool", "tool_call_id": "e2", "content": "denied"}),
        line(20, "tool", callId="e2", name="write", ok=False),
        line(21, "task_end", status="done", turns=1, tools=2, durationMs=10, head="bbb222",
             patch={"blob": "patch1", "bytes": 80}, untracked=["notes/new.md"]),
    ])


# --------------------------------------------------------------------------- harness


class TakeoutTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        self.dest = Path(self._tmp.name) / "out"
        self._saved = {k: os.environ.get(k) for k in SCRUB_ENV | {"HOME"}}
        for key in SCRUB_ENV:
            os.environ.pop(key, None)
        os.environ["HOME"] = str(self.home)

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def run_cli(
        self, *args: str, env: dict[str, str] | None = None, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        full_env = {k: v for k, v in os.environ.items() if k not in SCRUB_ENV}
        full_env["HOME"] = str(self.home)
        full_env.update(env or {})
        return subprocess.run(
            [sys.executable, str(TAKEOUT), *args], capture_output=True, text=True, env=full_env, cwd=cwd, check=False,
            input=stdin if stdin is not None else "",
        )

    def export(self, *args: str, env: dict[str, str] | None = None, cwd: Path | None = None) -> dict:
        proc = self.run_cli("export", "--dest", str(self.dest), *args, env=env, cwd=cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    @staticmethod
    def read(result: dict, key: str) -> str:
        return Path(result["files"][key]).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- per-agent exports


class ClaudeCodeTests(TakeoutTestCase):
    def test_export_layout_rendering_and_redaction(self) -> None:
        source = claude_fixture(self.home, "s1", "List files")
        result = self.export("--agent", "claude-code", "--session", "s1")
        folder = Path(result["folder"])
        self.assertTrue(folder.name.startswith("Claude Code - List files ("), folder.name)
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")

        self.assertIn("Please list the files.", conv)
        self.assertIn("There is one file: a.py.", conv)
        self.assertNotIn("hidden", conv)  # system-reminder stripped
        self.assertNotIn("Base directory for this skill", conv)  # isMeta skipped
        self.assertNotIn("Bash", conv)  # no tools in conversation-only

        self.assertIn("**Tool call:** `Bash`", full)
        self.assertIn("**Tool result:** `Bash`", full)
        self.assertIn("<summary>Thinking</summary>", full)
        self.assertNotIn(FAKE_SECRET, full)
        self.assertIn("[REDACTED:", full)

        meta = json.loads((folder / "metadata.json").read_text())
        self.assertEqual(meta["counts"]["user_messages"], 1)
        self.assertEqual(meta["counts"]["tool_calls"], 1)
        self.assertTrue(meta["redaction"]["counts"])
        self.assertEqual(meta["extra"]["git_branch"], "main")
        self.assertEqual((folder / "raw" / source.name).read_bytes(), source.read_bytes())  # verbatim
        self.assertFalse((folder / "SUMMARY.md").exists())  # the agent writes it

    def test_no_redact_keeps_secret(self) -> None:
        claude_fixture(self.home, "s1", "List files")
        result = self.export("--agent", "claude-code", "--session", "s1", "--no-redact", "--no-raw")
        self.assertIn(FAKE_SECRET, self.read(result, "transcript"))
        self.assertFalse(Path(result["folder"], "raw").exists())

    def test_current_chat_via_env(self) -> None:
        claude_fixture(self.home, "s1", "List files")
        result = self.export("--agent", "claude-code", env={"CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertEqual(result["session_id"], "s1")
        self.assertEqual(result["detection"], "env:CLAUDE_CODE_SESSION_ID")

    def test_marker_fallback(self) -> None:
        claude_fixture(self.home, "older", "Other chat", cwd="/elsewhere")
        claude_fixture(self.home, "target", "Marked chat", extra_text="takeout-marker-abc123")
        result = self.export("--agent", "claude-code", "--marker", "takeout-marker-abc123")
        self.assertEqual((result["session_id"], result["detection"]), ("target", "marker"))

    def test_reexport_after_retitle_renames_the_same_folder(self) -> None:
        # Agents often retitle a chat after its first task (mca did in a live trial); a second export
        # must refresh and rename the existing folder, not create a duplicate.
        source = claude_fixture(self.home, "s1", "First prompt title")
        first = self.export("--agent", "claude-code", "--session", "s1")
        Path(first["folder"], "SUMMARY.md").write_text("# summary\n", encoding="utf-8")
        with source.open("a") as fh:
            fh.write(json.dumps({"type": "custom-title", "customTitle": "Better title", "sessionId": "s1"}) + "\n")
        again = self.export("--agent", "claude-code", "--session", "s1")
        self.assertIn("Better title", again["folder"])
        self.assertFalse(Path(first["folder"]).exists())
        self.assertEqual([p.name for p in self.dest.iterdir()], [Path(again["folder"]).name])
        self.assertTrue(again["summary_exists"])

    def test_reexport_refreshes_same_folder_and_title_clash_gets_suffix(self) -> None:
        claude_fixture(self.home, "s1", "Same title")
        first = self.export("--agent", "claude-code", "--session", "s1")
        again = self.export("--agent", "claude-code", "--session", "s1")
        self.assertEqual(first["folder"], again["folder"])
        claude_fixture(self.home, "s2", "Same title")
        other = self.export("--agent", "claude-code", "--session", "s2")
        self.assertNotEqual(first["folder"], other["folder"])
        self.assertTrue(other["folder"].endswith("(2)"), other["folder"])

    def test_folder_date_is_local_not_utc(self) -> None:
        # A chat last active at 18:32 UTC on Dec 4 is 00:02 on Dec 5 in India: the folder must carry
        # the local date, like the headers inside it, and a re-export in another zone renames it.
        # A Claude Code chat's last activity is its file's mtime, so pin that to the same instant as
        # the records: without it the export is dated "now" and the test only passes on the day it ran.
        source = claude_fixture(self.home, "s1", "Late chat")
        source.write_text(source.read_text(encoding="utf-8").replace("2026-11-30T10:00:", "2026-12-04T18:32:"), encoding="utf-8")
        last_active = datetime(2026, 12, 4, 18, 32, 9, tzinfo=timezone.utc).timestamp()
        os.utime(source, (last_active, last_active))
        ist = self.export("--agent", "claude-code", "--session", "s1", env={"TZ": "Asia/Kolkata"})
        self.assertTrue(ist["folder"].endswith("(2026-12-05)"), ist["folder"])
        self.assertIn("2026-12-05 00:02", ist["for_summary"]["header"])
        utc = self.export("--agent", "claude-code", "--session", "s1", env={"TZ": "UTC"})
        self.assertTrue(utc["folder"].endswith("(2026-12-04)"), utc["folder"])
        self.assertEqual([p.name for p in self.dest.iterdir()], [Path(utc["folder"]).name])


class CodexTests(TakeoutTestCase):
    def test_export_skips_injected_context(self) -> None:
        codex_fixture(self.home)
        result = self.export("--agent", "codex", env={"CODEX_THREAD_ID": CODEX_ID})
        self.assertEqual(result["detection"], "env:CODEX_THREAD_ID")
        self.assertEqual(result["title"], "Add a provider")
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertIn("Add the Tencent provider.", conv)
        self.assertIn("Added the provider.", conv)
        for injected in ("AGENTS.md instructions", "environment_context", "You are Codex."):
            self.assertNotIn(injected, full)
        self.assertIn("Need to inspect config.", full)
        self.assertIn('"cmd": "cat config.json"', full)  # arguments pretty-printed
        self.assertIn('{"providers": []}', full)  # output unwrapped from {"output": ...}
        meta = json.loads(Path(result["files"]["metadata"]).read_text())
        self.assertEqual(meta["cwd"], "/work/codex")
        self.assertEqual(meta["extra"]["models"], ["gpt-6"])


    def test_legacy_rollout_and_subagent_messages(self) -> None:
        legacy_id = "bb97478f-26c3-4d30-843b-f6273f2e061b"
        write_jsonl(self.home / ".codex" / "archived_sessions" / f"rollout-2025-09-11T16-21-23-{legacy_id}.jsonl", [
            {"id": legacy_id, "timestamp": "2025-09-11T10:51:23.755Z", "instructions": None, "git": {"branch": "main"}},
            {"record_type": "state"},
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>\n  <cwd>/work/tui</cwd>\n</environment_context>"}]},
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Make the TUI faster."}]},
            {"type": "function_call", "name": "shell", "arguments": json.dumps({"command": ["ls"]}), "call_id": "c1"},
            {"type": "function_call_output", "call_id": "c1", "output": "main.rs"},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Profiled and fixed."}]},
        ])
        result = self.export("--agent", "codex", "--session", legacy_id)
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertIn("Make the TUI faster.", conv)
        self.assertIn("Profiled and fixed.", conv)
        self.assertIn("main.rs", full)
        self.assertEqual(result["cwd"], "/work/tui")

        sub_id = "01a1592f-1dda-7751-809f-22a8a411c375"
        write_jsonl(self.home / ".codex" / "sessions" / "2026" / "10" / "20" / f"rollout-2026-10-20T17-30-22-{sub_id}.jsonl", [
            {"timestamp": "2026-10-20T12:00:00Z", "type": "session_meta", "payload": {"id": sub_id, "cwd": "/work/pr"}},
            {"timestamp": "2026-10-20T12:00:01Z", "type": "response_item", "payload": {
                "type": "agent_message", "author": "/root", "recipient": "/root/pr_review",
                "content": [{"type": "input_text", "text": "Message Type: NEW_TASK"}, {"type": "encrypted_content", "encrypted_content": "gAAA"}]}},
            {"timestamp": "2026-10-20T12:00:02Z", "type": "response_item", "payload": {
                "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Review done."}]}},
        ])
        full = self.read(self.export("--agent", "codex", "--session", sub_id), "transcript")
        self.assertIn("Message from /root → /root/pr_review", full)
        self.assertNotIn("gAAA", full)


class OpenCodeTests(TakeoutTestCase):
    def test_export_reads_uncheckpointed_wal(self) -> None:
        conn = opencode_fixture(self.home, keep_open=True)
        try:
            wal = self.home / ".local" / "share" / "opencode" / "opencode.db-wal"
            self.assertGreater(wal.stat().st_size, 0)
            result = self.export("--agent", "opencode", "--session", "ses_1")
        finally:
            assert conn is not None
            conn.close()
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertIn("Plan the Sarvam integration.", conv)
        self.assertIn("Here is the plan.", conv)
        self.assertNotIn("Called the Read tool", conv)  # synthetic part
        self.assertIn("**Tool result:** `read`", full)
        self.assertIn("**Tool error:** `bash`", full)
        raw = json.loads(Path(result["folder"], "raw", "opencode-export.json").read_text())
        self.assertEqual(raw["info"]["id"], "ses_1")
        self.assertEqual(len(raw["messages"]), 2)
        meta = json.loads(Path(result["files"]["metadata"]).read_text())
        self.assertEqual(meta["extra"]["child_sessions"], ["ses_child"])

    def test_newest_in_folder_fallback(self) -> None:
        opencode_fixture(self.home)
        result = self.export("--agent", "opencode", "--cwd", "/work/oc")
        self.assertEqual((result["session_id"], result["detection"]), ("ses_1", "newest-in-folder"))


class AntigravityTests(TakeoutTestCase):
    def test_export_decodes_protobuf_steps(self) -> None:
        antigravity_fixture(self.home)
        result = self.export("--agent", "antigravity", env={"ANTIGRAVITY_CONVERSATION_ID": AG_ID})
        self.assertEqual(result["title"], "Launch post")
        self.assertEqual(result["cwd"], "/work/ag")
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertIn("Draft an X post for the launch.", conv)
        self.assertIn("Here is your post.", conv)
        self.assertRegex(conv, r"## User · 2026-\d\d-\d\d \d\d:\d\d")
        self.assertIn("**Tool call:** `run_command`", full)
        self.assertIn('"CommandLine": "ls"', full)
        self.assertIn("poster.png", full)
        self.assertIn("Planning the post.", full)
        self.assertIn("sub-agent finished", full)
        raw = Path(result["folder"], "raw")
        self.assertTrue((raw / f"{AG_ID}.db").is_file())
        self.assertTrue((raw / "task.md").is_file())


class PiTests(TakeoutTestCase):
    def test_export_renders_active_branch_only(self) -> None:
        path = pi_fixture(self.home)
        result = self.export("--agent", "pi", env={"PI_SESSION_FILE": str(path)})
        self.assertEqual(result["detection"], "env:PI_SESSION_FILE")
        self.assertEqual(result["title"], "Parser refactor")
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertIn("Refactor the parser.", conv)
        self.assertIn("Refactored with a table.", conv)
        self.assertNotIn("Abandoned approach.", full)
        self.assertIn("**Tool result:** `read`", full)
        meta = json.loads(Path(result["files"]["metadata"]).read_text())
        self.assertEqual(meta["extra"]["entries_on_other_branches"], 1)
        self.assertEqual(meta["extra"]["models"], ["anthropic/claude-opus-5-5"])

    def test_newest_in_folder_uses_pi_cwd_encoding(self) -> None:
        pi_fixture(self.home, cwd="/work/pi")
        result = self.export("--agent", "pi", "--cwd", "/work/pi")
        self.assertEqual(result["detection"], "newest-in-folder")
        self.assertEqual(result["session_id"], PI_ID)


class McaTests(TakeoutTestCase):
    def test_export_uses_prompts_blobs_and_last_title(self) -> None:
        mca_fixture(self.home)
        result = self.export("--agent", "mca", "--session", MCA_ID)
        self.assertEqual(result["title"], "PR title and description")
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        self.assertEqual(conv.count("Update the PR description."), 1)  # prompt, not the duplicated user message
        self.assertNotIn("expanded mentions", conv)
        self.assertIn("Updated the PR.", conv)
        self.assertIn("long tool output from a blob", full)
        self.assertIn("**Tool error:** `bash`", full)
        self.assertIn("Start with git status.", full)
        meta = json.loads(Path(result["files"]["metadata"]).read_text())
        self.assertEqual(meta["extra"]["git_branch"], "mri/x")

    def test_current_chat_via_env(self) -> None:
        path = mca_fixture(self.home)
        result = self.export("--agent", "mca", env={"MCA_SESSION_ID": MCA_ID, "MCA_SESSION_FILE": str(path)})
        self.assertEqual((result["session_id"], result["detection"]), (MCA_ID, "env:MCA_SESSION_ID"))
        by_file = self.export("--agent", "mca", env={"MCA_SESSION_FILE": str(path)})
        self.assertEqual((by_file["session_id"], by_file["detection"]), (MCA_ID, "env:MCA_SESSION_FILE"))

    def test_newest_in_folder_via_index(self) -> None:
        mca_fixture(self.home, cwd=str(self.home))
        result = self.export("--agent", "mca", cwd=self.home)
        self.assertEqual((result["session_id"], result["detection"]), (MCA_ID, "newest-in-folder"))

    def test_notes_permissions_skills_and_compaction_are_shown(self) -> None:
        mca_rich_fixture(self.home)
        result = self.export("--agent", "mca", "--session", MCA_RICH_ID)
        conv, full = self.read(result, "conversation"), self.read(result, "transcript")
        for text in (
            "> **Note:** MCA runtime notice. The 32-call tool budget has 1 remaining.",
            "> **Note:** Switched to Build mode.",
            "> **Note:** Skill loaded by the user: session-takeout",
            "Earlier context was compacted here.",
        ):
            self.assertIn(text, conv)
            self.assertIn(text if "compacted" not in text else "Checkpoint: we compared the docs.", full)
        self.assertIn("> Permission: read `/outside/notes.txt` — allowed once", full)
        self.assertIn("> Instructions loaded: `AGENTS.md`", full)
        self.assertIn("> This task changed 3 file(s): `src/a.ts`, `docs/b.md`, `notes/new.md`", full)
        self.assertNotIn("Permission:", conv)  # one-line events stay in the transcript only
        # The notice comes before the reply it explains; the reply's headings sit below the turn heading.
        self.assertLess(conv.index("tool budget"), conv.index("### Findings"))
        self.assertIn("#### Gaps", conv)
        self.assertIn("# not a heading", conv)

    def test_for_summary_has_header_links_files_commits_and_cost(self) -> None:
        mca_rich_fixture(self.home)
        result = self.export("--agent", "mca", "--session", MCA_RICH_ID)
        facts = result["for_summary"]
        self.assertTrue(facts["header"].startswith(f"**Agent:** mca · **Session:** `{MCA_RICH_ID}` · **Folder:** `/work/mca`"))
        self.assertIn("**Dates:** ", facts["header"])
        self.assertEqual(facts["dates_local"]["start"], takeout.local_display("2026-12-04T06:04:50+00:00"))
        self.assertEqual(
            [(link["url"], link["via"]) for link in facts["links"]],
            [
                ("https://code.claude.com/docs/en/headless", "user"),
                ("https://code.claude.com/docs/en/cli-reference", "web_fetch"),
                ("https://github.com/o/r/pull/22", "github"),
            ],
        )
        self.assertEqual(facts["changed_files"], ["src/a.ts", "docs/b.md", "notes/new.md", "src/c.ts"])  # not the failed write
        self.assertEqual(facts["commits"], [{"from": "aaa111", "to": "bbb222"}])  # /work/mca is not a Git checkout
        usage = facts["usage"]
        self.assertEqual(usage["requests"], 4)  # three replies and one compaction summary
        self.assertEqual(usage["tokens"]["prompt"], 400)
        self.assertEqual(usage["cost"], {"USD": 0.71})  # 0.10 + 0.25 (late) + 0.30 + 0.05 + title 0.01
        meta = json.loads(Path(result["files"]["metadata"]).read_text())
        self.assertEqual(meta["links"], facts["links"])
        self.assertEqual(meta["extra"]["modes"], ["plan", "build"])
        self.assertIn("summary --folder", result["summary_command"])
        self.assertIn(f"--session {MCA_RICH_ID}", result["refresh_command"])


class SummaryCommandTests(TakeoutTestCase):
    def test_writes_redacted_summary_and_survives_reexport(self) -> None:
        mca_fixture(self.home)
        result = self.export("--agent", "mca", "--session", MCA_ID)
        folder = result["folder"]
        proc = self.run_cli("summary", "--folder", folder, stdin=f"# PR title\n\nKey was {FAKE_SECRET}\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual((out["replaced"], out["redaction"]["counts"]), (False, {"openai-key": 1}))
        summary = Path(folder, "SUMMARY.md").read_text(encoding="utf-8")
        self.assertNotIn(FAKE_SECRET, summary)
        self.assertIn("[REDACTED:api-key]", summary)
        again = self.export("--agent", "mca", "--session", MCA_ID)
        self.assertTrue(again["summary_exists"])
        meta = json.loads(Path(again["files"]["metadata"]).read_text())
        self.assertIn("written_at", meta["summary"])  # kept across the re-export
        replaced = self.run_cli("summary", "--folder", folder, stdin="# PR title\n")
        self.assertTrue(json.loads(replaced.stdout)["replaced"])

    def test_refuses_empty_input_and_non_export_folders(self) -> None:
        mca_fixture(self.home)
        folder = self.export("--agent", "mca", "--session", MCA_ID)["folder"]
        empty = self.run_cli("summary", "--folder", folder, stdin="  \n")
        self.assertEqual(empty.returncode, 2)
        self.assertIn("empty", empty.stderr)
        self.assertFalse(Path(folder, "SUMMARY.md").exists())
        stray = self.run_cli("summary", "--folder", str(self.home), stdin="# x\n")
        self.assertEqual(stray.returncode, 2)
        self.assertIn("not a session-takeout export folder", stray.stderr)


# --------------------------------------------------------------------------- CLI behaviour


class CliTests(TakeoutTestCase):
    def test_list_spans_agents(self) -> None:
        claude_fixture(self.home, "s1", "List files")
        codex_fixture(self.home)
        pi_fixture(self.home)
        proc = self.run_cli("list", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        agents = {row["agent"] for row in json.loads(proc.stdout)}
        self.assertEqual(agents, {"claude-code", "codex", "pi"})

    def test_ambiguous_title_lists_candidates(self) -> None:
        claude_fixture(self.home, "s1", "Launch plan v1")
        claude_fixture(self.home, "s2", "Launch plan v2")
        proc = self.run_cli("export", "--dest", str(self.dest), "--title", "launch plan")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("2 chats match", proc.stderr)
        self.assertIn("s1", proc.stderr)
        self.assertIn("s2", proc.stderr)
        unique = self.export("--title", "plan v2")
        self.assertEqual((unique["session_id"], unique["detection"]), ("s2", "title-match"))

    def test_unknown_session_is_a_clean_error(self) -> None:
        proc = self.run_cli("export", "--agent", "codex", "--session", "nope", "--dest", str(self.dest))
        self.assertEqual(proc.returncode, 2)
        self.assertTrue(proc.stderr.startswith("error:"), proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_nested_agents_pick_the_most_recent_log(self) -> None:
        # Codex launched from a Claude Code terminal inherits CLAUDE_CODE_SESSION_ID, and Codex's
        # sandbox blocks `ps`; the inner agent logged the takeout command last.
        outer = claude_fixture(self.home, "outer", "Outer chat", extra_text="run session-takeout later")
        inner = codex_fixture(self.home)
        with inner.open("a") as fh:
            fh.write(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": "exec",
                                 "arguments": "python3 takeout.py export", "call_id": "c9"}}) + "\n")
        os.utime(outer, (TS, TS))
        os.environ["CLAUDE_CODE_SESSION_ID"] = "outer"
        os.environ["CODEX_THREAD_ID"] = CODEX_ID
        self.assertEqual(takeout._innermost_by_activity(["claude-code", "codex"]), "codex")
        os.utime(inner, (TS, TS))
        self.assertIsNone(takeout._innermost_by_activity(["claude-code", "codex"]))  # a tie: ask for --agent

    def test_marker_command_format(self) -> None:
        proc = self.run_cli("marker")
        self.assertRegex(proc.stdout.strip(), r"^takeout-marker-[0-9a-f]{16}$")


class UnitTests(unittest.TestCase):
    def test_redaction_patterns(self) -> None:
        samples = {
            "anthropic-key": "key sk-ant-api03-" + "x" * 30,
            "github-token": "ghp_" + "a" * 36,
            "aws-key": "AKIA" + "ABCDEFGHIJKLMNOP",
            "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlc2lnbg",
            "url-credentials": "postgres://admin:hunter22@db.example.com/app",
            "secret-assignment": "export DB_PASSWORD=correcthorsebattery",
            "private-key": "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----",
            "bearer": "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345",
        }
        for kind, text in samples.items():
            counts: dict[str, int] = {}
            out = takeout.redact(text, counts)
            self.assertIn(kind, counts, f"{kind}: {out}")
            self.assertIn("REDACTED", out)
        clean = "Run ls in /Users/me/project and commit 3ecdd43."
        self.assertEqual(takeout.redact(clean, {}), clean)

    def test_secret_assignment_spares_code(self) -> None:
        # Found by sweeping 358 real chats: these were being blanked although none is a secret.
        code = [
            '"max_output_tokens": 16000',
            "tokens: designTokens.dark",
            "reasoningTokens: completion.reasoning",
            "apiKey: process.env.OPENROUTER_API_KEY",
            'apiKeyEnv: "OPENROUTER_API_KEY"',
            "const TOKEN_FACTORY = 'https://api.example.com/tf'",
            "client = Parallel(api_key=os.environ['PARALLEL_API_KEY'])",
            "token = this.options.secrets",
            "TOKEN=OPENROUTER_API_KEY",
            "token: focus-visible-ring",
            "startToken: ++this.position",
        ]
        for text in code:
            counts: dict[str, int] = {}
            self.assertEqual(takeout.redact(text, counts), text, text)
            self.assertNotIn("secret-assignment", counts, text)

    def test_secret_assignment_still_redacts_values(self) -> None:
        secrets_ = {
            "GITHUB_TOKEN=abc123def456ghi789": "abc123def456ghi789",
            '{"api_key": "Zx81mQ0pLk22vB7"}': "Zx81mQ0pLk22vB7",
            "export DB_PASSWORD=correcthorsebattery": "correcthorsebattery",
            "client_secret: 9f8e7d6c5b4a3f2e": "9f8e7d6c5b4a3f2e",
            "HF_TOKEN='hf-dev-0000aaaa1111'": "hf-dev-0000aaaa1111",
        }
        for text, value in secrets_.items():
            counts: dict[str, int] = {}
            out = takeout.redact(text, counts)
            self.assertNotIn(value, out, text)
            self.assertEqual(counts.get("secret-assignment"), 1, text)

    def test_agent_from_process(self) -> None:
        cases = {
            ("/Users/me/Library/Application Support/Claude/claude-code/2.1/claude.app/Contents/MacOS/claude", ""): "claude-code",
            ("/opt/homebrew/bin/codex", "codex exec"): "codex",
            ("/Users/me/.opencode/bin/opencode", "opencode"): "opencode",
            ("/Applications/Antigravity.app/Contents/Resources/bin/language_server", ""): "antigravity",
            ("node", "node /usr/local/bin/pi --continue"): "pi",
            ("node", "node /opt/homebrew/bin/mca run task"): "mca",
            ("node", "node /opt/homebrew/lib/node_modules/minimal-coding-agent/dist/cli.js"): "mca",
            ("/bin/zsh", "-zsh"): None,
        }
        for (comm, args), expected in cases.items():
            self.assertEqual(takeout.agent_from_process(comm, args), expected, comm)

    def test_prompt_title_and_folder_names(self) -> None:
        prompt = "Warm-up: what is 17 times 3? Answer in one line. Then use $session-takeout to export."
        self.assertEqual(takeout.prompt_title(prompt), "Warm-up: what is 17 times 3?")
        self.assertEqual(takeout.prompt_title("fix it"), "fix it")
        self.assertLessEqual(len(takeout.prompt_title("word " * 40)), 60)
        self.assertEqual(takeout.safe_name("Use $skill `now`: a/b"), "Use skill now a b")

    def test_demote_headings_skips_code(self) -> None:
        text = "# Top\n## Sub\n###### Deep\n#tag\n```\n# code\n```\n~~~~\n## also code\n~~~~\n  ### Indented"
        self.assertEqual(
            takeout.demote_headings(text),
            "### Top\n#### Sub\n###### Deep\n#tag\n```\n# code\n```\n~~~~\n## also code\n~~~~\n  ##### Indented",
        )

    def test_changed_files_from_tool_calls(self) -> None:
        sess = takeout.Session("claude-code", "s", cwd="/work/p")
        sess.events = [
            takeout.Event("tool_call", json.dumps({"file_path": "/work/p/src/x.py"}), "Edit", call_id="a"),
            takeout.Event("tool_call", json.dumps({"input": "*** Begin Patch\n*** Update File: lib/y.py\n*** Add File: z.md\n"}), "apply_patch", call_id="b"),
            takeout.Event("tool_call", json.dumps({"file_path": "/elsewhere/w.txt"}), "Write", call_id="c"),
            takeout.Event("tool_call", json.dumps({"file_path": "/work/p/bad.py"}), "Edit", call_id="d"),
            takeout.Event("tool_result", "error", "Edit", call_id="d", is_error=True),
            takeout.Event("tool_call", json.dumps({"path": "/work/p/read-only.py"}), "Read", call_id="e"),
        ]
        self.assertEqual(takeout.collect_changed_files(sess), ["src/x.py", "lib/y.py", "z.md", "/elsewhere/w.txt"])

    def test_fence_survives_backticks(self) -> None:
        block = takeout.fence("```js\ncode\n```")
        self.assertTrue(block.startswith("````"))

    def test_protobuf_path_reader(self) -> None:
        payload = pb(20, pb(1, "reply") + pb(3, "thought")) + pb(5, pb(1, pb(1, TS)))
        self.assertEqual(takeout.pb_str(payload, (20, 1)), "reply")
        self.assertEqual(takeout.pb_str(payload, (20, 3)), "thought")
        self.assertEqual(takeout.pb_str(payload, (19, 2)), "")
        self.assertEqual(takeout.pb_timestamp(payload, (5, 1)), takeout.to_iso(TS))


class SkillSpecTests(unittest.TestCase):
    def test_frontmatter_and_links(self) -> None:
        raw = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
        self.assertIsNotNone(match)
        assert match is not None
        frontmatter, body = match.groups()
        self.assertIn("name: session-takeout", frontmatter)
        self.assertLess(len(raw.splitlines()), 500)
        for rel in re.findall(r"\]\(((?:references|scripts|assets)/[^)]+)\)", body):
            self.assertTrue((SKILL_DIR / rel).is_file(), rel)
        for agent in takeout.AGENTS:
            self.assertTrue((SKILL_DIR / "references" / f"{agent}.md").is_file(), agent)

    def test_versions_match(self) -> None:
        plugin = json.loads((REPO_PKG / ".claude-plugin" / "plugin.json").read_text())
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(f'version: "{plugin["version"]}"', skill)
        self.assertEqual(plugin["version"], takeout.VERSION)


if __name__ == "__main__":
    unittest.main()
