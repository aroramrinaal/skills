"""`messages`: any message of an mca session by number, prompts and final responses only. Read-only, no model call."""

from __future__ import annotations

import os

from .constants import SES_ID_RE
from .errors import Fail
from .util import emit
from .discovery import has_feature, mca_bin, mca_info, session_messages
from .records import require_run


def messages_mca():
    """The mca executable, once it is known to have `sessions messages`."""
    binary = mca_bin()
    if not binary:
        raise Fail("mca not found. Install Minimal Coding Agent, or set MCA_CREW_BIN.", 127, "mca_unavailable")
    if not has_feature(mca_info(binary, os.environ.get("MCA_CREW_CONFIG")), "session-messages"):
        raise Fail("this mca can't list a session's messages (no `session-messages` feature). Update mca "
                   "(`mca update`). `relay.py status RUN --full` still has a run's own report.", 1, "mca_incompatible")
    return binary


def trim(message):
    """Drop empty metadata, and the text that only repeats structured_output. The content itself stays whole."""
    content = ("text", "structured_output")
    kept = {key: value for key, value in message.items()
            if value is not None and (key in content or value not in ("", [], {}))}
    if "structured_output" in kept:
        kept.pop("text", None)
    return kept


def cmd_messages(args):
    # mca owns the selector's syntax; only a value it could take for a flag is stopped here.
    if args.which and args.which.startswith("-"):
        raise Fail(f"WHICH {args.which!r} can't start with '-'; use a number, or last-1 to count from the end")
    view = {}
    session_id = args.ref
    if not SES_ID_RE.fullmatch(args.ref):
        record = require_run(args.ref)
        session_id = record["mca"].get("session_id")
        if not session_id:
            raise Fail(f"run {record['run_id']} has no mca session id yet (a fork reports its own when it ends); "
                       f"check `status {record['run_id']}`", 1, "error")
        view["run_id"] = record["run_id"]
    chat, code = session_messages(messages_mca(), session_id, args.which)
    view.update(session_id=session_id, total=chat.get("total"),
                messages=[trim(message) for message in chat.get("messages") or []])
    return emit(view, code)
