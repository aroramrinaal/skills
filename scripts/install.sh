#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

MODE="install"
FORCE=0
SELECTED_TARGETS="agents,claude,codex,cursor,opencode,gemini"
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
  --targets LIST    Comma-separated subset of: agents,claude,codex,cursor,opencode,gemini
  -h, --help        Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --verify) MODE="verify"; shift ;;
    --uninstall) MODE="uninstall"; shift ;;
    --force) FORCE=1; shift ;;
    --skill) SELECTED_SKILLS="${2:?missing skill list}"; shift 2 ;;
    --targets) SELECTED_TARGETS="${2:?missing targets list}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

target_dir_for() {
  case "$1" in
    agents)   printf '%s\n' "${HOME}/.agents/skills" ;;
    claude)   printf '%s\n' "${HOME}/.claude/skills" ;;
    codex)    printf '%s\n' "${CODEX_HOME:-${HOME}/.codex}/skills" ;;
    cursor)   printf '%s\n' "${HOME}/.cursor/skills" ;;
    opencode) printf '%s\n' "${XDG_CONFIG_HOME:-${HOME}/.config}/opencode/skills" ;;
    gemini)   printf '%s\n' "${HOME}/.gemini/skills" ;;
    *) echo "Unknown target: $1" >&2; return 2 ;;
  esac
}

# Discover all <repo>/<pkg>/skills/<name>/SKILL.md directories.
SKILL_PATHS=()
while IFS= read -r skill_md; do
  [[ -n "${skill_md}" ]] && SKILL_PATHS+=("$(dirname "${skill_md}")")
done < <(find "${REPO_ROOT}" -mindepth 4 -maxdepth 4 -path "*/skills/*/SKILL.md" -not -path "*/.git/*" | sort)

if [[ ${#SKILL_PATHS[@]} -eq 0 ]]; then
  echo "Error: no skills found under ${REPO_ROOT}/*/skills/*/SKILL.md" >&2
  exit 1
fi

FILTERED_SKILLS=()
if [[ -n "${SELECTED_SKILLS}" ]]; then
  IFS=',' read -r -a WANTED <<< "${SELECTED_SKILLS}"
  for wanted in "${WANTED[@]}"; do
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

errors=0

for skill_src in "${FILTERED_SKILLS[@]}"; do
  skill_name="$(basename "${skill_src}")"

  if [[ "${MODE}" == "install" ]]; then
    for target in "${TARGETS[@]}"; do
      base="$(target_dir_for "${target}")"
      dest="${base}/${skill_name}"
      mkdir -p "${base}"

      if [[ -L "${dest}" ]]; then
        current="$(readlink "${dest}")"
        if [[ "${current}" == "${skill_src}" ]]; then
          printf '[ok]      %-14s %-9s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
        elif [[ "${FORCE}" -eq 1 ]]; then
          rm "${dest}"
          ln -s "${skill_src}" "${dest}"
          printf '[updated] %-14s %-9s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
        else
          printf '[skip]    %-14s %-9s %s points to %s (use --force to replace)\n' "${skill_name}" "${target}" "${dest}" "${current}" >&2
          errors=$((errors + 1))
        fi
      elif [[ -e "${dest}" ]]; then
        printf '[skip]    %-14s %-9s %s exists and is not a symlink (move or remove it manually)\n' "${skill_name}" "${target}" "${dest}" >&2
        errors=$((errors + 1))
      else
        ln -s "${skill_src}" "${dest}"
        printf '[linked]  %-14s %-9s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${skill_src}"
      fi
    done
    continue
  fi

  if [[ "${MODE}" == "uninstall" ]]; then
    for target in "${TARGETS[@]}"; do
      base="$(target_dir_for "${target}")"
      dest="${base}/${skill_name}"
      if [[ -L "${dest}" ]]; then
        current="$(readlink "${dest}")"
        if [[ "${current}" == "${skill_src}" ]]; then
          rm "${dest}"
          printf '[removed] %-14s %-9s %s\n' "${skill_name}" "${target}" "${dest}"
        else
          printf '[kept]    %-14s %-9s %s points elsewhere (%s)\n' "${skill_name}" "${target}" "${dest}" "${current}"
        fi
      else
        printf '[absent]  %-14s %-9s %s\n' "${skill_name}" "${target}" "${dest}"
      fi
    done
    continue
  fi

  # Verify mode
  for target in "${TARGETS[@]}"; do
    base="$(target_dir_for "${target}")"
    dest="${base}/${skill_name}"
    if [[ -L "${dest}" && -f "${dest}/SKILL.md" ]]; then
      current="$(readlink "${dest}")"
      if [[ "${current}" == "${skill_src}" ]]; then
        printf '[ok]      %-14s %-9s %s -> %s\n' "${skill_name}" "${target}" "${dest}" "${current}"
      else
        printf '[warn]    %-14s %-9s %s points to %s (expected %s)\n' "${skill_name}" "${target}" "${dest}" "${current}" "${skill_src}" >&2
        errors=$((errors + 1))
      fi
    else
      printf '[missing] %-14s %-9s %s\n' "${skill_name}" "${target}" "${dest}" >&2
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
    python3 -m py_compile "${py_scripts[@]}"
    printf '[ok]      %-14s scripts   %d Python script(s) compiled cleanly\n' "${skill_name}" "${#py_scripts[@]}"
  fi
done

exit $((errors > 0 ? 1 : 0))
