"""session-takeout internals. Run `scripts/takeout.py`; it is the only entry point.

Standard library only (Python 3.10+). Modules, in import order (each imports only those above it):

  constants, errors      agent names, display names, session/presence env vars; TakeoutError
  model                  Event, SessionRef, Session: what every adapter produces
  util, protobuf         shared helpers (time, text, JSONL/zstd, SQLite snapshots); schema-less protobuf
  agent_base             the Adapter interface
  agent_<name>           one adapter per agent: claude_code, codex, opencode, antigravity, pi, mca
  agents                 ADAPTERS registry and adapter(); how to add an agent
  detection              which agent is running, which chat is current
  redaction, rendering   secret redaction; Markdown output
  facts, export          SUMMARY.md facts; writing the export folder
  cli                    argument parsing and the subcommands

Keep this package one level deep under scripts/: the repo's validator and installer compile-check
scripts/*.py and scripts/<dir>/*.py only.
"""
