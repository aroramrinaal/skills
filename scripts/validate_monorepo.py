#!/usr/bin/env python3
"""Validate aroramrinaal/skills monorepo manifests and Agent Skills spec compliance."""

from __future__ import annotations

import json
import py_compile
import re
import sys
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
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_frontmatter(raw: str, path: Path) -> tuple[dict[str, str], str, list[str]]:
    errors: list[str] = []
    if not raw.startswith("---\n"):
        return {}, raw, [f"{path}: SKILL.md must start with YAML frontmatter '---'"]
    parts = raw.split("\n---\n", 1)
    if len(parts) != 2:
        return {}, raw, [f"{path}: SKILL.md missing closing '---' delimiter"]

    fm_block, body = parts[0][4:], parts[1]
    fields: dict[str, str] = {}
    lines = fm_block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0].isspace():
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

        if rest in {">", ">-", ">+", "|", "|-", "|+"}:
            i += 1
            block_lines: list[str] = []
            while i < len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                if lines[i].strip():
                    block_lines.append(lines[i].strip())
                i += 1
            fields[key] = " ".join(block_lines)
        else:
            fields[key] = rest.strip("\"'")
            i += 1
    return fields, body, errors


def validate_skill_dir(skill_dir: Path) -> tuple[str | None, list[str]]:
    errors: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return None, [f"{skill_dir}: missing SKILL.md"]

    raw = skill_md.read_text(encoding="utf-8")
    fields, body, fm_errors = parse_frontmatter(raw, skill_md)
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

    for rel in re.findall(r"\]\(((?:references|assets|scripts)/[^)#]+)\)", body):
        target = (skill_dir / rel).resolve()
        if not target.is_file() or not str(target).startswith(str(skill_dir.resolve())):
            errors.append(f"{skill_md}: broken or escaping relative link {rel!r}")

    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        for py_file in sorted(scripts_dir.glob("*.py")):
            try:
                py_compile.compile(str(py_file), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"{py_file}: syntax error: {exc}")

    return name or None, errors


def validate_marketplace(discovered_skills: dict[str, Path]) -> list[str]:
    errors: list[str] = []
    mp_path = REPO_ROOT / ".claude-plugin" / "marketplace.json"
    if not mp_path.is_file():
        return [f"Missing {mp_path}"]

    data = json.loads(mp_path.read_text(encoding="utf-8"))
    if not data.get("name") or not isinstance(data.get("plugins"), list):
        return [f"{mp_path}: requires 'name' and 'plugins' array"]

    seen_plugins: set[str] = set()
    for entry in data["plugins"]:
        pname = entry.get("name")
        source = entry.get("source")
        if not pname or not isinstance(source, str) or not source.startswith("./"):
            errors.append(f"{mp_path}: invalid plugin entry {entry!r}")
            continue
        if pname in seen_plugins:
            errors.append(f"{mp_path}: duplicate plugin {pname!r}")
        seen_plugins.add(pname)

        pkg_dir = (REPO_ROOT / source).resolve()
        if not pkg_dir.is_dir():
            errors.append(f"{mp_path}: plugin source {source!r} does not exist")
            continue

        plugin_json_path = pkg_dir / ".claude-plugin" / "plugin.json"
        if not plugin_json_path.is_file():
            errors.append(f"{pkg_dir}: missing .claude-plugin/plugin.json")
            continue

        pjson = json.loads(plugin_json_path.read_text(encoding="utf-8"))
        if pjson.get("name") != pname:
            errors.append(f"{plugin_json_path}: name {pjson.get('name')!r} != marketplace name {pname!r}")
        if "version" in entry and "version" in pjson:
            errors.append(f"{plugin_json_path}: version declared in both marketplace.json and plugin.json")

        pkg_skills_dir = pkg_dir / "skills"
        if not pkg_skills_dir.is_dir() or not any(pkg_skills_dir.glob("*/SKILL.md")):
            errors.append(f"{pkg_dir}: expected at least one skill under {pkg_skills_dir}")

    # Ensure every discovered skill belongs to a registered package.
    for sname, sdir in discovered_skills.items():
        pkg_name = sdir.relative_to(REPO_ROOT).parts[0]
        if pkg_name not in seen_plugins:
            errors.append(f"Skill {sname!r} in package {pkg_name!r} is not listed in .claude-plugin/marketplace.json")

    return errors


def validate_skills_sh(discovered_skills: dict[str, Path]) -> list[str]:
    errors: list[str] = []
    cfg_path = REPO_ROOT / "skills.sh.json"
    if not cfg_path.is_file():
        return [f"Missing {cfg_path}"]

    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    allowed_top = {"$schema", "schema", "notGrouped", "groupings", "paths"}
    extra = set(data.keys()) - allowed_top
    if extra:
        errors.append(f"{cfg_path}: unexpected top-level keys {sorted(extra)}")

    paths = data.get("paths", [])
    if not isinstance(paths, list) or not paths:
        errors.append(f"{cfg_path}: 'paths' must be a non-empty array")
    else:
        for p in paths:
            if not isinstance(p, str) or not p.startswith("./"):
                errors.append(f"{cfg_path}: path {p!r} must start with './'")
                continue
            target = (REPO_ROOT / p).resolve()
            if not target.is_dir():
                errors.append(f"{cfg_path}: declared path {p!r} does not exist")

    for group in data.get("groupings", []):
        for skill_name in group.get("skills", []):
            if skill_name not in discovered_skills:
                errors.append(f"{cfg_path}: grouped skill {skill_name!r} was not discovered in repo")

    return errors


def main() -> int:
    errors: list[str] = []
    discovered: dict[str, Path] = {}

    skill_mds = sorted(
        p for p in REPO_ROOT.glob("*/skills/*/SKILL.md") if ".git" not in p.parts
    )
    if not skill_mds:
        print("FAIL: no skills found under <package>/skills/<skill>/SKILL.md", file=sys.stderr)
        return 1

    for skill_md in skill_mds:
        skill_dir = skill_md.parent
        name, skill_errors = validate_skill_dir(skill_dir)
        errors.extend(skill_errors)
        if name:
            if name in discovered:
                errors.append(f"Duplicate skill name {name!r}: {discovered[name]} and {skill_dir}")
            discovered[name] = skill_dir

    errors.extend(validate_marketplace(discovered))
    errors.extend(validate_skills_sh(discovered))

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1

    print(f"OK: validated {len(discovered)} skill(s) ({', '.join(sorted(discovered))}), marketplace.json, and skills.sh.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
