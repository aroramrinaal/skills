#!/usr/bin/env python3
"""Validate aroramrinaal/skills monorepo manifests and Agent Skills spec compliance."""

from __future__ import annotations

import json
import py_compile
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ALLOWED_FRONTMATTER_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}
MARKETPLACE_ONLY_PLUGIN_KEYS = {"source", "category", "strict"}
EXCLUDED_ROOT_DIRS = {".git", ".github", ".claude-plugin", "scripts", "docs", "test", "tests"}
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BLOCK_SCALAR_RE = re.compile(r"^[>|][0-9]*[-+]?(?:\s+#.*)?$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def strip_matching_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def parse_frontmatter(raw: str, path: Path) -> tuple[dict[str, str], dict[str, str], str, list[str]]:
    errors: list[str] = []
    normalized = raw.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, {}, normalized, [f"{path}: SKILL.md must start with YAML frontmatter '---'"]

    rest_after_open = normalized[4:]
    closing_match = re.search(r"^---[ \t]*(?:\n|\Z)", rest_after_open, re.MULTILINE)
    if not closing_match:
        return {}, {}, normalized, [f"{path}: SKILL.md missing closing '---' delimiter"]

    fm_block = rest_after_open[: closing_match.start()]
    body = rest_after_open[closing_match.end() :]

    fields: dict[str, str] = {}
    metadata: dict[str, str] = {}
    lines = fm_block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0].isspace():
            errors.append(f"{path}: unexpected indented frontmatter line: {line!r}")
            i += 1
            continue
        if ":" not in line:
            errors.append(f"{path}: malformed frontmatter line: {line!r}")
            i += 1
            continue

        key, rest = line.split(":", 1)
        key = key.strip()
        rest = rest.strip()
        if key not in ALLOWED_FRONTMATTER_KEYS:
            errors.append(f"{path}: non-standard agentskills.io frontmatter key {key!r}")

        if key == "metadata" and not rest:
            i += 1
            while i < len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                sub = lines[i].strip()
                if sub and not sub.startswith("#"):
                    if ":" not in sub:
                        errors.append(f"{path}: malformed metadata entry {sub!r}")
                    else:
                        mk, mv = sub.split(":", 1)
                        mv_clean = mv.strip()
                        if not mv_clean:
                            errors.append(f"{path}: metadata.{mk.strip()} must be a flat string value")
                        else:
                            metadata[mk.strip()] = strip_matching_quotes(mv_clean)
                i += 1
            fields[key] = "present"
            continue

        if BLOCK_SCALAR_RE.match(rest):
            i += 1
            block_lines: list[str] = []
            while i < len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                if lines[i].strip():
                    block_lines.append(lines[i].strip())
                i += 1
            fields[key] = " ".join(block_lines)
            continue

        # Support single-line or multi-line plain scalars.
        value_parts = [strip_matching_quotes(rest)] if rest else []
        i += 1
        while i < len(lines) and lines[i].strip() and lines[i][0].isspace():
            value_parts.append(lines[i].strip())
            i += 1
        fields[key] = " ".join(value_parts)

    return fields, metadata, body, errors


def validate_openai_yaml(yaml_path: Path, skill_name: str) -> list[str]:
    errors: list[str] = []
    raw = yaml_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    fields: dict[str, str] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        k, v = stripped.split(":", 1)
        v = v.strip()
        if v:
            fields[k.strip()] = strip_matching_quotes(v)

    if not fields.get("display_name"):
        errors.append(f"{yaml_path}: missing interface.display_name")

    short_desc = fields.get("short_description", "")
    if not short_desc:
        errors.append(f"{yaml_path}: missing interface.short_description")
    elif not (25 <= len(short_desc) <= 64):
        errors.append(
            f"{yaml_path}: interface.short_description length {len(short_desc)} outside Codex 25..64 range"
        )

    default_prompt = fields.get("default_prompt", "")
    if default_prompt and f"${skill_name}" not in default_prompt:
        errors.append(f"{yaml_path}: default_prompt should reference ${skill_name}")

    brand_color = fields.get("brand_color", "")
    if brand_color and not HEX_COLOR_RE.match(brand_color):
        errors.append(f"{yaml_path}: invalid hex brand_color {brand_color!r}")

    return errors


def validate_skill_dir(skill_dir: Path) -> tuple[str | None, dict[str, str], list[str]]:
    errors: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return None, {}, [f"{skill_dir}: missing SKILL.md"]

    raw = skill_md.read_text(encoding="utf-8")
    fields, metadata, body, fm_errors = parse_frontmatter(raw, skill_md)
    errors.extend(fm_errors)

    name = fields.get("name", "")
    desc = fields.get("description", "")
    compat = fields.get("compatibility", "")

    if not name:
        errors.append(f"{skill_md}: missing required 'name'")
    else:
        if name != skill_dir.name:
            errors.append(f"{skill_md}: frontmatter name {name!r} != directory name {skill_dir.name!r}")
        if not NAME_RE.match(name) or len(name) > 64:
            errors.append(f"{skill_md}: invalid skill name {name!r}")

    if not desc:
        errors.append(f"{skill_md}: missing required 'description'")
    elif len(desc) > 1024:
        errors.append(f"{skill_md}: description exceeds 1024 chars ({len(desc)})")

    if compat and len(compat) > 500:
        errors.append(f"{skill_md}: compatibility exceeds 500 chars ({len(compat)})")

    line_count = len(raw.splitlines())
    if line_count > 500:
        errors.append(f"{skill_md}: exceeds 500-line recommendation ({line_count} lines)")

    resolved_skill_dir = skill_dir.resolve()
    for rel in re.findall(r"\]\(((?:\./)?(?:references|assets|scripts)/[^)#]+)\)", body):
        target = (skill_dir / rel).resolve()
        if not target.is_relative_to(resolved_skill_dir) or not target.exists():
            errors.append(f"{skill_md}: broken or escaping relative link {rel!r}")

    openai_yaml = skill_dir / "agents" / "openai.yaml"
    if openai_yaml.is_file() and name:
        errors.extend(validate_openai_yaml(openai_yaml, name))

    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        py_files = sorted(
            p for p in scripts_dir.rglob("*.py")
            if "__pycache__" not in p.parts and len(p.relative_to(scripts_dir).parts) <= 2
        )
        if py_files:
            with tempfile.TemporaryDirectory() as tmpdir:
                for idx, py_file in enumerate(py_files):
                    try:
                        py_compile.compile(
                            str(py_file),
                            cfile=str(Path(tmpdir) / f"{idx}_{py_file.stem}.pyc"),
                            doraise=True,
                        )
                    except py_compile.PyCompileError as exc:
                        errors.append(f"{py_file}: syntax error: {exc}")

    return name or None, metadata, errors


def load_json_file(path: Path) -> tuple[dict | None, str | None]:
    if not path.is_file():
        return None, f"Missing {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, f"{path}: invalid JSON ({exc})"
    if not isinstance(data, dict):
        return None, f"{path}: root JSON value must be an object"
    return data, None


def validate_marketplace(
    discovered_skills: dict[str, Path],
    skill_metadata: dict[str, dict[str, str]],
) -> list[str]:
    errors: list[str] = []
    mp_path = REPO_ROOT / ".claude-plugin" / "marketplace.json"
    data, load_err = load_json_file(mp_path)
    if load_err or data is None:
        return [load_err or f"Failed to load {mp_path}"]

    if not data.get("name") or not isinstance(data.get("plugins"), list):
        return [f"{mp_path}: requires 'name' and 'plugins' array"]
    owner = data.get("owner")
    if not isinstance(owner, dict) or not owner.get("name"):
        errors.append(f"{mp_path}: requires 'owner.name'")

    plugin_root = ""
    meta = data.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get("pluginRoot"), str):
        if not meta["pluginRoot"].startswith("./"):
            errors.append(f"{mp_path}: metadata.pluginRoot must start with './'")
        else:
            plugin_root = meta["pluginRoot"]

    seen_plugins: set[str] = set()
    registered_skill_dirs: set[Path] = set()

    for entry in data["plugins"]:
        if not isinstance(entry, dict):
            errors.append(f"{mp_path}: plugin entry must be an object")
            continue
        pname = entry.get("name")
        source = entry.get("source")
        if not pname or not isinstance(source, str) or not source.startswith("./"):
            errors.append(f"{mp_path}: invalid plugin entry {entry!r}")
            continue
        if pname in seen_plugins:
            errors.append(f"{mp_path}: duplicate plugin {pname!r}")
        seen_plugins.add(pname)

        pkg_dir = (REPO_ROOT / plugin_root / source).resolve()
        if not pkg_dir.is_relative_to(REPO_ROOT.resolve()) or not pkg_dir.is_dir():
            errors.append(f"{mp_path}: plugin source {source!r} does not exist inside repo")
            continue

        strict = entry.get("strict", True)
        plugin_json_path = pkg_dir / ".claude-plugin" / "plugin.json"
        pjson: dict | None = None
        if plugin_json_path.is_file():
            pjson, pj_err = load_json_file(plugin_json_path)
            if pj_err:
                errors.append(pj_err)
            elif pjson is not None:
                if pjson.get("name") != pname:
                    errors.append(
                        f"{plugin_json_path}: name {pjson.get('name')!r} != marketplace name {pname!r}"
                    )
                if "version" in entry and "version" in pjson:
                    errors.append(
                        f"{plugin_json_path}: version declared in both marketplace.json and plugin.json"
                    )
                bad_keys = sorted(MARKETPLACE_ONLY_PLUGIN_KEYS.intersection(pjson.keys()))
                if bad_keys:
                    errors.append(f"{plugin_json_path}: marketplace-only keys not allowed here: {bad_keys}")
        elif strict is not False:
            errors.append(f"{pkg_dir}: missing .claude-plugin/plugin.json (set strict: false if intentional)")

        pkg_skills: list[Path] = []
        if isinstance(entry.get("skills"), list):
            for rel_skill in entry["skills"]:
                if not isinstance(rel_skill, str) or not rel_skill.startswith("./"):
                    errors.append(f"{mp_path}: plugin {pname!r} skill path {rel_skill!r} must start with './'")
                    continue
                sdir = (pkg_dir / rel_skill).resolve()
                if not (sdir / "SKILL.md").is_file():
                    errors.append(f"{mp_path}: plugin {pname!r} skill path {rel_skill!r} missing SKILL.md")
                else:
                    pkg_skills.append(sdir)
        else:
            pkg_skills_dir = pkg_dir / "skills"
            if pkg_skills_dir.is_dir():
                pkg_skills.extend(p.parent.resolve() for p in sorted(pkg_skills_dir.glob("*/SKILL.md")))

        if not pkg_skills:
            errors.append(f"{pkg_dir}: expected at least one skill for plugin {pname!r}")
            continue

        for sdir in pkg_skills:
            registered_skill_dirs.add(sdir)
            sname = sdir.name
            skill_ver = skill_metadata.get(sname, {}).get("version")
            plugin_ver = pjson.get("version") if pjson else entry.get("version")
            if skill_ver and plugin_ver and str(skill_ver) != str(plugin_ver):
                errors.append(
                    f"{sdir}: SKILL.md metadata.version ({skill_ver}) != plugin version ({plugin_ver})"
                )

    for sname, sdir in discovered_skills.items():
        if sdir.resolve() in registered_skill_dirs:
            continue
        # A package without .claude-plugin/ is Agent Skills-only: it is deliberately not offered to
        # Claude Code (e.g. claude-crew, which delegates work *to* Claude Code from other agents).
        if not (sdir.parent.parent / ".claude-plugin").exists():
            continue
        errors.append(
            f"Skill {sname!r} at {sdir.relative_to(REPO_ROOT)} is not registered in .claude-plugin/marketplace.json"
        )

    return errors


def validate_skills_sh(discovered_skills: dict[str, Path]) -> list[str]:
    errors: list[str] = []
    cfg_path = REPO_ROOT / "skills.sh.json"
    data, load_err = load_json_file(cfg_path)
    if load_err or data is None:
        return [load_err or f"Failed to load {cfg_path}"]

    allowed_top = {"$schema", "schema", "notGrouped", "groupings", "paths"}
    extra = set(data.keys()) - allowed_top
    if extra:
        errors.append(f"{cfg_path}: unexpected top-level keys {sorted(extra)}")

    not_grouped = data.get("notGrouped")
    if not_grouped is not None and not_grouped not in {"top", "bottom"}:
        errors.append(f"{cfg_path}: notGrouped must be 'top' or 'bottom'")

    declared_containers: list[Path] = []
    paths = data.get("paths", [])
    if not isinstance(paths, list) or not paths:
        errors.append(f"{cfg_path}: 'paths' must be a non-empty array")
    else:
        seen_paths: set[str] = set()
        for p in paths:
            if not isinstance(p, str) or not p.startswith("./") or "\\" in p:
                errors.append(f"{cfg_path}: path {p!r} must start with './' and use POSIX slashes")
                continue
            if p in seen_paths:
                errors.append(f"{cfg_path}: duplicate path {p!r}")
            seen_paths.add(p)
            target = (REPO_ROOT / p).resolve()
            if not target.is_relative_to(REPO_ROOT.resolve()) or not target.is_dir():
                errors.append(f"{cfg_path}: declared path {p!r} does not exist inside repo")
            else:
                declared_containers.append(target)

    # Every discovered skill must live under either root ./skills or a declared skills.sh.json path.
    root_skills = (REPO_ROOT / "skills").resolve()
    valid_containers = declared_containers + ([root_skills] if root_skills.is_dir() else [])
    for sname, sdir in discovered_skills.items():
        if not any(sdir.resolve().is_relative_to(container) for container in valid_containers):
            errors.append(
                f"{cfg_path}: skill {sname!r} ({sdir.relative_to(REPO_ROOT)}) is not covered by 'paths'"
            )

    grouped_seen: set[str] = set()
    groupings = data.get("groupings", [])
    if not isinstance(groupings, list):
        errors.append(f"{cfg_path}: 'groupings' must be an array")
    else:
        for group in groupings:
            if not isinstance(group, dict) or not group.get("title") or not isinstance(group.get("skills"), list):
                errors.append(f"{cfg_path}: invalid grouping entry {group!r}")
                continue
            for skill_name in group["skills"]:
                if skill_name not in discovered_skills:
                    errors.append(f"{cfg_path}: grouped skill {skill_name!r} was not discovered in repo")
                if skill_name in grouped_seen:
                    errors.append(f"{cfg_path}: skill {skill_name!r} listed in multiple groupings")
                grouped_seen.add(skill_name)

    return errors


def discover_repo_skills() -> list[Path]:
    found: list[Path] = []
    for pkg_dir in sorted(REPO_ROOT.iterdir()):
        if not pkg_dir.is_dir() or pkg_dir.name in EXCLUDED_ROOT_DIRS or pkg_dir.name.startswith("."):
            continue
        skills_dir = pkg_dir / "skills"
        if not skills_dir.is_dir():
            continue
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            found.append(skill_md)
    return found


def main() -> int:
    errors: list[str] = []
    discovered: dict[str, Path] = {}
    skill_metadata: dict[str, dict[str, str]] = {}

    skill_mds = discover_repo_skills()
    if not skill_mds:
        print("FAIL: no skills found under <package>/skills/<skill>/SKILL.md", file=sys.stderr)
        return 1

    for skill_md in skill_mds:
        skill_dir = skill_md.parent
        name, metadata, skill_errors = validate_skill_dir(skill_dir)
        errors.extend(skill_errors)
        if name:
            if name in discovered:
                errors.append(f"Duplicate skill name {name!r}: {discovered[name]} and {skill_dir}")
            discovered[name] = skill_dir
            skill_metadata[name] = metadata

    errors.extend(validate_marketplace(discovered, skill_metadata))
    errors.extend(validate_skills_sh(discovered))

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1

    print(
        f"OK: validated {len(discovered)} skill(s) ({', '.join(sorted(discovered))}), "
        "marketplace.json, and skills.sh.json"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
