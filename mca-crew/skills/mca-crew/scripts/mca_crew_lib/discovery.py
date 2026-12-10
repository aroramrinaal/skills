"""What the installed mca offers, from `mca info --json`: features, providers, models, efforts and keys.
Also the small `mca sessions` calls."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .constants import HEADLESS_SCHEMA, INFO_SCHEMA, MESSAGES_SCHEMA, REQUIRED_FEATURES, SES_ID_RE
from .errors import Fail
from .util import data_dir_environment


def mca_bin():
    configured = os.environ.get("MCA_CREW_BIN")
    if configured:
        path = Path(configured).expanduser().resolve()
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    return shutil.which("mca")


def config_args(config):
    return ["--config", config] if config else []


def mca_info(binary, config=None):
    """`mca info --json`: version, providers, keys, models and headless features. No network."""
    try:
        proc = subprocess.run([binary, "info", "--json", *config_args(config)],
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"could not run mca info: {exc}", 1, "mca_incompatible")
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        info = None
    if proc.returncode != 0 or not isinstance(info, dict):
        detail = (proc.stderr.strip() or proc.stdout.strip())[-500:]
        raise Fail("`mca info --json` failed; this mca predates headless discovery or its config is "
                   f"invalid. Update mca. {detail}".strip(), 1, "mca_incompatible")
    return info


def info_problems(info):
    """What makes this mca unusable for the relay; empty when it is fine."""
    problems = []
    headless = info.get("headless") if isinstance(info.get("headless"), dict) else {}
    if info.get("schema") != INFO_SCHEMA:
        problems.append(f"mca info schema {info.get('schema')!r} is not {INFO_SCHEMA}")
    if headless.get("schema") != HEADLESS_SCHEMA:
        problems.append(f"mca headless schema {headless.get('schema')!r} is not {HEADLESS_SCHEMA}")
    features = set(headless.get("features") or [])
    missing = [name for name in REQUIRED_FEATURES if name not in features]
    if missing:
        problems.append("mca lacks headless features: " + ", ".join(missing))
    return problems


def require_info(binary, config=None):
    info = mca_info(binary, config)
    problems = info_problems(info)
    if problems:
        raise Fail("; ".join(problems) + ". Update mca (`mca update`); the relay never runs with a weaker "
                   "permission boundary.", 1, "mca_incompatible")
    return info


def providers(info):
    raw = info.get("providers") or {}
    items = raw.values() if isinstance(raw, dict) else raw
    return {p["id"]: p for p in items if isinstance(p, dict) and isinstance(p.get("id"), str)}


def models_of(provider):
    raw = provider.get("models") or {}
    if isinstance(raw, dict):
        return {alias: m for alias, m in raw.items() if isinstance(m, dict)}
    return {m.get("alias"): m for m in raw if isinstance(m, dict) and m.get("alias")}


def has_feature(info, name):
    return name in set(((info.get("headless") or {}).get("features")) or [])


def shorthand(info, provider_id, model):
    """A loose model name (`deepseek`, `glm`, `kimi`) -> (provider, alias), or None.

    Used only when the name is neither an alias nor a known id. A provider's id picks its default
    model; otherwise the first alias containing the name wins, checking the default provider first
    and then providers in config order, and preferring each provider's own default model.
    """
    table = providers(info)
    word = model.lower()
    if not provider_id and word in table:
        return word, table[word].get("default_model")
    default = info.get("default_provider")
    order = [provider_id] if provider_id else [default, *[p for p in table if p != default]]
    for pid in order:
        provider = table.get(pid)
        if not provider or (not provider_id and provider.get("has_key") is False):
            continue
        catalog = models_of(provider)
        hits = [alias for alias, entry in catalog.items()
                if word in alias.lower() or word in str(entry.get("id") or "").lower()]
        if hits:
            return pid, provider.get("default_model") if provider.get("default_model") in hits else hits[0]
    return None


def resolve_model(info, provider_id, model, exact=False):
    """What a --provider/--model pair names, as far as the deployment config knows it.

    mca takes an alias, `provider/alias`, or the provider's own model id. An id the config doesn't
    list still works with providers that route by id (OpenRouter), so it is passed through, and
    only its effort can't be checked against the model's own levels. `exact` skips loose names, for
    a model mca itself reported.
    """
    table = providers(info)
    explicit_provider = provider_id
    if provider_id and provider_id not in table:
        raise Fail(f"--provider {provider_id!r} isn't configured; configured providers: "
                   f"{', '.join(sorted(table)) or 'none'}")
    if model and "/" in model:
        head, tail = model.split("/", 1)
        if head in table and tail in models_of(table[head]) and (not provider_id or provider_id == head):
            provider_id, model = head, tail
    provider_id = provider_id or info.get("default_provider")
    provider = table.get(provider_id)
    if not provider:
        raise Fail("no provider is set: pass --provider (see `relay.py models`)")
    catalog = models_of(provider)
    alias = model or provider.get("default_model")
    entry = catalog.get(alias)
    if entry is None and alias:
        found = next((name for name, item in catalog.items() if item.get("id") == alias), None)
        if found:
            alias, entry = found, catalog[found]
    loose = None
    if entry is None and model and "/" not in model and not exact:
        loose = shorthand(info, explicit_provider, model)
        if loose:
            provider_id, alias = loose
            provider = table[provider_id]
            catalog = models_of(provider)
            entry = catalog.get(alias)
    return {
        "provider": provider_id, "alias": alias if entry is not None else None,
        "id": (entry or {}).get("id") or alias, "known": entry is not None,
        "efforts": (entry or provider).get("efforts") or [],
        "default_effort": (entry or provider).get("default_effort"),
        "has_key": provider.get("has_key"), "api_key_env": provider.get("api_key_env"),
        "currency": provider.get("currency"), "vision": (entry or {}).get("vision"),
        "context_window": (entry or {}).get("context_window"),
        "shorthand": model if loose else None,
    }


def new_session_id(binary):
    try:
        proc = subprocess.run([binary, "sessions", "new-id"], capture_output=True, text=True,
                              timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"could not run mca sessions new-id: {exc}", 1, "mca_incompatible")
    value = proc.stdout.strip()
    if proc.returncode != 0 or not SES_ID_RE.fullmatch(value):
        raise Fail("`mca sessions new-id` gave no session id; update mca", 1, "mca_incompatible")
    return value


def session_messages(binary, session_id, which=None):
    """`mca sessions messages --json`: (its object, its exit code). It exits 1, still with JSON, when a picked
    response isn't done; without JSON its stderr says what is wrong with the session or the selector."""
    try:
        proc = subprocess.run([binary, "sessions", "messages", "--json", session_id, *([which] if which is not None else [])],
                              capture_output=True, text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL,
                              env={**os.environ, **data_dir_environment(os.environ)})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"could not run mca sessions messages: {exc}", 1, "error")
    try:
        chat = json.loads(proc.stdout)
    except ValueError:
        chat = None
    if not isinstance(chat, dict):
        detail = proc.stderr.strip()[-500:] or f"exit code {proc.returncode}, no JSON"
        raise Fail(f"`mca sessions messages` failed for {session_id}: {detail}", 1, "error")
    if chat.get("schema") != MESSAGES_SCHEMA:
        raise Fail(f"mca sessions messages schema {chat.get('schema')!r} is not {MESSAGES_SCHEMA}", 1, "mca_incompatible")
    return chat, proc.returncode
