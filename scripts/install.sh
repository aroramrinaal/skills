#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

MODE="install"
FORCE=0
SELECTED_TARGETS="agents,claude,codex,cursor,opencode,gemini,antigravity"
SELECTED_SKILLS=""

usage() {
  cat <<EOF
Usage: $(basename "$0") [--verify | --uninstall] [--force] [--skill NAME[,NAME...]] [--targets LIST]

Discovers pure Agent Skills under <package>/skills/<skill-name>/SKILL.md and
symlinks them into local Agent Skills directories.

Options:
  --verify          Verify symlinks, SKILL.md presence, and compile-check bundled Python scripts
  --uninstall       Remove symlinks pointing to skills in this repo
  --force           Replace conflicting symlinks (never deletes real directories)
  --skill LIST      Comma-separated skill names to operate on (default: all discovered skills)
  --targets LIST    Comma-separated subset of: agents,claude,codex,cursor,opencode,gemini,antigravity
                    (default: all of them; mca reads ~/.agents/skills, Antigravity reads ~/.gemini/config/skills)

Packages without .claude-plugin/plugin.json (such as claude-crew, which delegates
to Claude Code) are not Claude Code skills and are never linked into ~/.claude/skills.
  -h, --help        Show this help
EOF
}

require_value() {
  if [[ $# -lt 2 || -z "$2" || "$2" == -* ]]; then
    echo "Error: option $1 requires a non-empty value" >&2
    usage >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --verify) MODE="verify"; shift ;;
    --uninstall) MODE="uninstall"; shift ;;
    --force) FORCE=1; shift ;;
    --skill) require_value "$@"; SELECTED_SKILLS="$2"; shift 2 ;;
    --targets) require_value "$@"; SELECTED_TARGETS="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

canonical_path() {
  python3 -B -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"
}

target_dir_for() {
  case "$1" in
    agents)      printf '%s\n' "${HOME}/.agents/skills" ;;
    claude)      printf '%s\n' "${HOME}/.claude/skills" ;;
    codex)       printf '%s\n' "${CODEX_HOME:-${HOME}/.codex}/skills" ;;
    cursor)      printf '%s\n' "${HOME}/.cursor/skills" ;;
    opencode)    printf '%s\n' "${XDG_CONFIG_HOME:-${HOME}/.config}/opencode/skills" ;;
    gemini)      printf '%s\n' "${HOME}/.gemini/skills" ;;
    antigravity) printf '%s\n' "${HOME}/.gemini/config/skills" ;;
    *) echo "Unknown target: $1" >&2; return 2 ;;
  esac
}

# True when TARGET is Claude Code and SKILL_SRC's package is not a Claude Code plugin.
not_for_claude() {
  [[ "$1" == "claude" && ! -f "$(dirname "$(dirname "$2")")/.claude-plugin/plugin.json" ]]
}

# Discover all <repo>/<pkg>/skills/<name>/SKILL.md directories, excluding non-package folders.
SKILL_PATHS=()
for pkg_dir in "${REPO_ROOT}"/*; do
  [[ -d "${pkg_dir}" ]] || continue
  pkg_base="$(basename "${pkg_dir}")"
  case "${pkg_base}" in
    .*|scripts|docs|test|tests) continue ;;
  esac
  [[ -d "${pkg_dir}/skills" ]] || continue
  for skill_md in "${pkg_dir}"/skills/*/SKILL.md; do
    [[ -f "${skill_md}" ]] || continue
    SKILL_PATHS+=("$(canonical_path "$(dirname "${skill_md}")")")
  done
done

if [[ ${#SKILL_PATHS[@]} -eq 0 ]]; then
  echo "Error: no skills found under ${REPO_ROOT}/<package>/skills/<name>/SKILL.md" >&2
  exit 1
fi

FILTERED_SKILLS=()
if [[ -n "${SELECTED_SKILLS}" ]]; then
  IFS=',' read -r -a WANTED <<< "${SELECTED_SKILLS}"
  for wanted in "${WANTED[@]}"; do
    [[ -n "${wanted}" ]] || continue
    matched=0
    for path in "${SKILL_PATHS[@]}"; do
      if [[ "$(basename "${path}")" == "${wanted}" ]]; then
        FILTERED_SKILLS+=("${path}")
        matched=1
        break
      fi
    done
    if [[ "${matched}" -eq 0 ]]; then
      echo "Error: unknown skill '${wanted}'" >&2
      exit 1
    fi
  done
else
  FILTERED_SKILLS=("${SKILL_PATHS[@]}")
fi

IFS=',' read -r -a TARGETS <<< "${SELECTED_TARGETS}"
if [[ ${#TARGETS[@]} -eq 0 ]]; then
  echo "Error: --targets must include at least one target" >&2
  exit 2
fi

errors=0

for skill_src in "${FILTERED_SKILLS[@]}"; do
  skill_name="$(basename "${skill_src}")"

  if [[ "${MODE}" == "install" ]]; then
    for target in "${TARGETS[@]}"; do
      base="$(target_dir_for "${target}")"
      dest="${base}/${skill_name}"
      if not_for_claude "${target}" "${skill_src}"; then
        printf '[n/a]     %-14s %-11s not a Claude Code skill (no .claude-plugin/plugin.json)\n' "${skill_name}" "${target}"
        continue
      fi
      mkdir -p "${base}"

      if [[ -L "${dest}" ]]; then
        current="$(canonical_path "${dest}")"
        if [[ "${current}" == "${skill_src}" ]]; then
          printf '[ok]      %-14s %-11s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
        elif [[ "${FORCE}" -eq 1 ]]; then
          rm "${dest}"
          ln -s "${skill_src}" "${dest}"
          printf '[updated] %-14s %-11s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
        else
          printf '[skip]    %-14s %-11s %s points to %s (use --force to replace)\n' "${skill_name}" "${target}" "${dest}" "${current}" >&2
          errors=$((errors + 1))
        fi
      elif [[ -e "${dest}" ]]; then
        printf '[skip]    %-14s %-11s %s exists and is not a symlink (move or remove it manually)\n' "${skill_name}" "${target}" "${dest}" >&2
        errors=$((errors + 1))
      else
        ln -s "${skill_src}" "${dest}"
        printf '[linked]  %-14s %-11s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
      fi
    done
    continue
  fi

  if [[ "${MODE}" == "uninstall" ]]; then
    for target in "${TARGETS[@]}"; do
      base="$(target_dir_for "${target}")"
      dest="${base}/${skill_name}"
      if [[ -L "${dest}" ]]; then
        current="$(canonical_path "${dest}")"
        if [[ "${current}" == "${skill_src}" ]]; then
          rm "${dest}"
          printf '[removed] %-14s %-11s %s\n' "${skill_name}" "${target}" "${dest}"
        else
          printf '[kept]    %-14s %-11s %s points elsewhere (%s)\n' "${skill_name}" "${target}" "${dest}" "${current}"
        fi
      else
        printf '[absent]  %-14s %-11s %s\n' "${skill_name}" "${target}" "${dest}"
      fi
    done
    continue
  fi

  # Verify mode
  for target in "${TARGETS[@]}"; do
    base="$(target_dir_for "${target}")"
    dest="${base}/${skill_name}"
    if not_for_claude "${target}" "${skill_src}"; then
      printf '[n/a]     %-14s %-11s not a Claude Code skill\n' "${skill_name}" "${target}"
      continue
    fi
    if [[ -L "${dest}" && -f "${dest}/SKILL.md" ]]; then
      current="$(canonical_path "${dest}")"
      if [[ "${current}" == "${skill_src}" ]]; then
        printf '[ok]      %-14s %-11s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${current}"
      else
        printf '[warn]    %-14s %-11s %s points to %s (expected %s)\n' "${skill_name}" "${target}" "${dest}" "${current}" "${skill_src}" >&2
        errors=$((errors + 1))
      fi
    else
      printf '[missing] %-14s %-11s %s\n' "${skill_name}" "${target}" "${dest}" >&2
      errors=$((errors + 1))
    fi
  done

  py_scripts=()
  if [[ -d "${skill_src}/scripts" ]]; then
    while IFS= read -r py_file; do
      [[ -n "${py_file}" ]] && py_scripts+=("${py_file}")
    done < <(find "${skill_src}/scripts" -maxdepth 2 -name "*.py" | sort)
  fi
  if [[ ${#py_scripts[@]} -gt 0 ]]; then
    if python3 -B -c '
import pathlib, py_compile, sys, tempfile
with tempfile.TemporaryDirectory() as td:
    for idx, src in enumerate(sys.argv[1:]):
        py_compile.compile(src, cfile=str(pathlib.Path(td) / f"{idx}.pyc"), doraise=True)
' "${py_scripts[@]}"; then
      printf '[ok]      %-14s %-11s %d Python script(s) compiled cleanly\n' "${skill_name}" "scripts" "${#py_scripts[@]}"
    else
      printf '[fail]    %-14s %-11s Python compile check failed\n' "${skill_name}" "scripts" >&2
      errors=$((errors + 1))
    fi
  fi
done

exit $((errors > 0 ? 1 : 0))
