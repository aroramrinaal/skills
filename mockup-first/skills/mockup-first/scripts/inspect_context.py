#!/usr/bin/env python3
"""Read-only project design-context scanner and screenshot data-URI helper for mockup-first.

Subcommands:
  scan         Extract real theme tokens, fonts, layout containers, chrome files,
               and parent mount locations for a target component (read-only).
  embed-image  Convert a local screenshot or UI crop (PNG/JPEG/WebP/SVG) into a
               compact self-contained data: URI for in-situ HTML mockups.

Zero external Python dependencies (Python 3.9+ stdlib only). Never writes inside
the target repository.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".astro",
    ".output",
    ".turbo",
    ".cache",
    ".vercel",
    "dist",
    "build",
    "out",
    "coverage",
    "__pycache__",
    ".venv",
    "venv",
    "vendor",
    "target",
}

CODE_EXTS = {
    ".tsx",
    ".ts",
    ".jsx",
    ".js",
    ".mjs",
    ".cjs",
    ".vue",
    ".svelte",
    ".astro",
    ".html",
    ".htm",
    ".mdx",
    ".md",
}

STYLE_EXTS = {".css", ".scss", ".sass", ".less"}

GLOBAL_CSS_HINTS = (
    "global",
    "globals",
    "app",
    "index",
    "main",
    "theme",
    "token",
    "tokens",
    "variable",
    "variables",
    "style",
    "styles",
    "base",
    "root",
)

CHROME_HINTS = (
    "header",
    "navbar",
    "nav",
    "topbar",
    "sidebar",
    "footer",
    "shell",
    "layout",
    "frame",
)

ROOT_LAYOUT_NAMES = {
    "layout.tsx",
    "layout.jsx",
    "layout.ts",
    "layout.js",
    "layout.svelte",
    "layout.astro",
    "_app.tsx",
    "_app.jsx",
    "_app.js",
    "_document.tsx",
    "_document.jsx",
    "app.tsx",
    "app.jsx",
    "app.vue",
    "index.html",
}

DEV_PORTS = (3000, 3001, 4173, 4321, 5173, 5174, 8000, 8080)

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def _emit(payload: dict[str, Any], exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return exit_code


def _read_text_safe(path: Path, max_bytes: int = 131072) -> str:
    try:
        raw = path.read_bytes()[:max_bytes]
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _walk_repo(root: Path, max_files: int = 2500) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Skip hidden dot-directories (e.g., .git, .claude/worktrees, .open-next, .next) and build/vendor dirs.
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        base = Path(dirpath)
        for fname in sorted(filenames):
            found.append(base / fname)
            if len(found) >= max_files:
                return found
    return found


def _detect_stack(root: Path) -> dict[str, list[str]]:
    frameworks: list[str] = []
    styling: list[str] = []
    animation: list[str] = []
    fonts: list[str] = []

    pkg_path = root / "package.json"
    deps: dict[str, str] = {}
    if pkg_path.is_file():
        try:
            pkg = json.loads(_read_text_safe(pkg_path))
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                block = pkg.get(key)
                if isinstance(block, dict):
                    deps.update({str(k): str(v) for k, v in block.items()})
        except json.JSONDecodeError:
            pass

    def has_dep(*names: str) -> bool:
        return any(n in deps for n in names)

    if has_dep("next"):
        frameworks.append("Next.js")
    if has_dep("astro"):
        frameworks.append("Astro")
    if has_dep("nuxt", "nuxt3"):
        frameworks.append("Nuxt")
    if has_dep("@sveltejs/kit", "svelte"):
        frameworks.append("Svelte")
    if has_dep("vue"):
        frameworks.append("Vue")
    if has_dep("react") and "Next.js" not in frameworks:
        frameworks.append("React")
    if has_dep("vite"):
        frameworks.append("Vite")
    if has_dep("@remix-run/react", "react-router"):
        frameworks.append("Remix / React Router")

    if has_dep("tailwindcss", "@tailwindcss/postcss", "@tailwindcss/vite"):
        tw_ver = deps.get("tailwindcss", "")
        styling.append(f"Tailwind CSS ({tw_ver})" if tw_ver else "Tailwind CSS")
    if has_dep("styled-components"):
        styling.append("styled-components")
    if has_dep("@emotion/react", "@emotion/styled"):
        styling.append("Emotion")
    if has_dep("sass", "sass-embedded"):
        styling.append("Sass/SCSS")
    if has_dep("radix-ui", "@radix-ui/react-dialog", "@radix-ui/react-popover", "class-variance-authority"):
        styling.append("Radix / shadcn-style primitives")

    if has_dep("framer-motion", "motion"):
        animation.append("Motion / Framer Motion")
    if has_dep("gsap"):
        animation.append("GSAP")
    if has_dep("@react-spring/web"):
        animation.append("React Spring")

    for dep in sorted(deps):
        if dep.startswith("@fontsource/"):
            fonts.append(dep.split("/", 1)[1])

    return {
        "frameworks": frameworks,
        "styling": styling,
        "animation": animation,
        "fonts": fonts,
    }


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def _extract_css_vars_from_text(text: str, max_tokens: int) -> tuple[dict[str, str], dict[str, str], list[str], list[str]]:
    clean = _strip_css_comments(text)
    light_vars: dict[str, str] = {}
    dark_vars: dict[str, str] = {}
    font_families: list[str] = []
    max_widths: list[str] = []

    # Extract @media (prefers-color-scheme: dark) blocks first so they map to dark_vars.
    media_dark_re = re.compile(
        r"@media\s*\([^)]*prefers-color-scheme\s*:\s*dark[^)]*\)\s*\{((?:[^{}]|\{[^{}]*\})*)\}",
        re.IGNORECASE | re.DOTALL,
    )
    for match in media_dark_re.finditer(clean):
        body = match.group(1)
        for vname, vval in re.findall(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;{}\n]+);", body):
            if len(dark_vars) < max_tokens:
                dark_vars[vname.strip()] = vval.strip()

    # Extract selector blocks (handles :root, @theme, .dark, [data-theme="dark"], etc.).
    block_re = re.compile(r"([^{}@;]+|@theme(?:\s+inline)?)\s*\{([^{}]*)\}", re.DOTALL)
    for match in block_re.finditer(clean):
        selector = " ".join(match.group(1).split())
        body = match.group(2)
        is_dark = bool(re.search(r"\.dark\b|data-theme\s*=\s*['\"]?dark|data-mode\s*=\s*['\"]?dark", selector, re.IGNORECASE))
        is_root = bool(re.search(r":root\b|@theme\b|\bhtml\b|\bbody\b", selector, re.IGNORECASE))
        if is_dark or is_root:
            target = dark_vars if is_dark else light_vars
            for vname, vval in re.findall(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;{}\n]+);", body):
                if len(target) < max_tokens and vname.strip() not in target:
                    target[vname.strip()] = vval.strip()

        for ff in re.findall(r"font-family\s*:\s*([^;{}\n]+);", body, re.IGNORECASE):
            val = " ".join(ff.split())
            if val and val not in font_families and len(font_families) < 10:
                font_families.append(val)

        for mw in re.findall(r"max-width\s*:\s*([^;{}\n]+);", body, re.IGNORECASE):
            val = " ".join(mw.split())
            if val and val not in max_widths and len(max_widths) < 12:
                max_widths.append(val)

    return light_vars, dark_vars, font_families, max_widths


def _extract_tailwind_hints(root: Path) -> dict[str, Any] | None:
    for name in (
        "tailwind.config.ts",
        "tailwind.config.js",
        "tailwind.config.mjs",
        "tailwind.config.cjs",
    ):
        cfg = root / name
        if cfg.is_file():
            text = _read_text_safe(cfg, max_bytes=32768)
            snippet_lines = [line.rstrip() for line in text.splitlines()[:120]]
            return {
                "path": name,
                "preview": "\n".join(snippet_lines),
            }
    return None


def _extract_layout_hints(root: Path, files: list[Path]) -> dict[str, Any]:
    root_layouts: list[str] = []
    chrome_files: list[str] = []
    container_widths: set[str] = set()
    detected_fonts: set[str] = set()

    for path in files:
        rel = path.relative_to(root).as_posix()
        lname = path.name.lower()
        stem = path.stem.lower()
        ext = path.suffix.lower()

        if lname in ROOT_LAYOUT_NAMES:
            # Skip non-component geometry/helper modules named layout.ts inside deep subtrees unless under app/.
            if lname in {"layout.ts", "layout.js"} and not re.search(r"(?:^|/)app/layout\.", rel):
                pass
            else:
                root_layouts.append(rel)
            text = _read_text_safe(path, max_bytes=32768)
            for m in re.findall(r"\bmax-w-(?:\[[^\]]+\]|[a-z0-9-]+)\b", text):
                container_widths.add(m)
            for m in re.findall(r"from\s+['\"]next/font/(?:google|local)['\"]|fonts\.googleapis\.com/css2\?[^'\"\s>]+", text):
                detected_fonts.add(m)
            for m in re.findall(r"import\s+\{([^}]+)\}\s+from\s+['\"]next/font/google['\"]", text):
                for part in m.split(","):
                    cleaned = part.strip()
                    if cleaned:
                        detected_fonts.add(f"next/font/google:{cleaned}")

        if ext in (CODE_EXTS - {".md", ".mdx"}) and any(h in stem for h in CHROME_HINTS):
            chrome_files.append(rel)

    # Prioritize true app roots (_app, _document, app/layout, top-level index.html) over scripts/previews.
    root_layouts.sort(key=lambda r: (1 if r.startswith(("scripts/", "docs/", "test/")) else 0, r.count("/"), r))
    chrome_files.sort(key=lambda r: (1 if r.startswith(("scripts/", "docs/", "test/")) else 0, r.count("/"), r))

    return {
        "root_layouts": root_layouts[:12],
        "chrome_files": chrome_files[:16],
        "container_widths": sorted(container_widths)[:16],
        "font_imports": sorted(detected_fonts)[:12],
    }


def _find_focus_context(root: Path, files: list[Path], focus: str) -> dict[str, Any]:
    focus_clean = focus.strip()
    focus_lower = focus_clean.lower()
    matched: list[Path] = []

    direct = (root / focus_clean).resolve()
    if direct.is_file():
        try:
            direct.relative_to(root)
            matched.append(direct)
        except ValueError:
            pass

    if not matched:
        # Score path matches by basename/path similarity.
        scored: list[tuple[int, Path]] = []
        tokens = [t for t in re.split(r"[^a-z0-9]+", focus_lower) if t]
        for path in files:
            if path.suffix.lower() not in (CODE_EXTS | STYLE_EXTS):
                continue
            rel_l = path.relative_to(root).as_posix().lower()
            stem_l = path.stem.lower()
            score = 0
            if stem_l == focus_lower or rel_l == focus_lower:
                score += 100
            elif focus_lower in stem_l:
                score += 60
            elif focus_lower in rel_l:
                score += 40
            elif tokens and all(t in rel_l for t in tokens):
                score += 25
            if score > 0:
                # Prefer UI source files over documentation markdown files when ranking focus targets.
                if path.suffix.lower() in {".md", ".mdx"}:
                    score -= 15
                scored.append((score, path))
        scored.sort(key=lambda item: (-item[0], len(item[1].as_posix())))
        matched = [p for _, p in scored[:6]]

    matched_rels = [p.relative_to(root).as_posix() for p in matched]
    stems = {p.stem for p in matched if len(p.stem) >= 3 and p.stem.lower() not in {"index", "page", "layout", "styles"}}

    mounted_in: list[str] = []
    if stems:
        pattern = re.compile(
            r"(?:from\s+['\"][^'\"]*(?:" + "|".join(re.escape(s) for s in sorted(stems)) + r")['\"]"
            r"|<\s*(?:" + "|".join(re.escape(s) for s in sorted(stems)) + r")\b)",
            re.IGNORECASE,
        )
        matched_set = set(matched)
        for path in files:
            if path in matched_set or path.suffix.lower() not in CODE_EXTS:
                continue
            text = _read_text_safe(path, max_bytes=65536)
            if pattern.search(text):
                mounted_in.append(path.relative_to(root).as_posix())
                if len(mounted_in) >= 15:
                    break

    sibling_files: list[str] = []
    if matched:
        parent = matched[0].parent
        try:
            for sib in sorted(parent.iterdir()):
                if sib.is_file() and sib != matched[0]:
                    sibling_files.append(sib.relative_to(root).as_posix())
                    if len(sibling_files) >= 12:
                        break
        except OSError:
            pass

    return {
        "query": focus_clean,
        "matched_files": matched_rels,
        "mounted_in": mounted_in,
        "sibling_files": sibling_files,
    }


def _probe_local_servers() -> list[str]:
    active: list[str] = []
    for port in DEV_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.05)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                active.append(f"http://localhost:{port}")
        except OSError:
            pass
        finally:
            sock.close()
    return active


def _cmd_scan(args: argparse.Namespace) -> int:
    root = Path(args.repo).resolve()
    if not root.is_dir():
        sys.stderr.write(f"Error: repository directory not found: {root}\n")
        return _emit({"ok": False, "error": f"Directory not found: {root}"}, 2)

    files = _walk_repo(root)
    stack = _detect_stack(root)

    # Prioritize global/theme stylesheets.
    css_candidates: list[tuple[int, Path]] = []
    for path in files:
        if path.suffix.lower() not in STYLE_EXTS:
            continue
        stem = path.stem.lower()
        rel = path.relative_to(root).as_posix().lower()
        priority = 2
        if any(h == stem for h in GLOBAL_CSS_HINTS):
            priority = 0
        elif any(h in rel for h in GLOBAL_CSS_HINTS):
            priority = 1
        css_candidates.append((priority, path))
    css_candidates.sort(key=lambda item: (item[0], len(item[1].as_posix())))

    light_vars: dict[str, str] = {}
    dark_vars: dict[str, str] = {}
    css_fonts: list[str] = []
    css_max_widths: list[str] = []
    scanned_css: list[str] = []

    for _, css_path in css_candidates[:12]:
        text = _read_text_safe(css_path, max_bytes=65536)
        lv, dv, ff, mw = _extract_css_vars_from_text(text, args.max_tokens)
        scanned_css.append(css_path.relative_to(root).as_posix())
        for k, v in lv.items():
            if len(light_vars) < args.max_tokens and k not in light_vars:
                light_vars[k] = v
        for k, v in dv.items():
            if len(dark_vars) < args.max_tokens and k not in dark_vars:
                dark_vars[k] = v
        for f in ff:
            if f not in css_fonts and len(css_fonts) < 10:
                css_fonts.append(f)
        for w in mw:
            if w not in css_max_widths and len(css_max_widths) < 12:
                css_max_widths.append(w)

    layout = _extract_layout_hints(root, files)
    for w in css_max_widths:
        if w not in layout["container_widths"]:
            layout["container_widths"].append(w)

    payload: dict[str, Any] = {
        "ok": True,
        "repo": str(root),
        "stack": stack,
        "theme": {
            "stylesheets": scanned_css,
            "css_variables": {
                "light": light_vars,
                "dark": dark_vars,
            },
            "font_families": css_fonts,
            "tailwind_config": _extract_tailwind_hints(root),
        },
        "layout": layout,
    }

    if args.focus:
        payload["focus"] = _find_focus_context(root, files, args.focus)

    if args.check_servers:
        payload["dev_servers"] = _probe_local_servers()

    return _emit(payload, 0)


def _image_dimensions(data: bytes, mime: str) -> tuple[int | None, int | None]:
    if mime == "image/png" and len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    if mime == "image/gif" and len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return w, h
    if mime == "image/jpeg" and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return w, h
            if i + 4 > len(data):
                break
            seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if seg_len < 2:
                break
            i += 2 + seg_len
    if mime == "image/webp" and len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return w, h
        if chunk == b"VP8 " and len(data) >= 30:
            w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
            return w, h
        if chunk == b"VP8L" and len(data) >= 25:
            bits = struct.unpack("<I", data[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return w, h
    return None, None


def _parse_crop(crop_str: str) -> tuple[int, int, int, int]:
    parts = [p.strip() for p in crop_str.split(",")]
    if len(parts) != 4:
        raise ValueError("--crop must be x,y,width,height (4 integers)")
    x, y, w, h = (int(p) for p in parts)
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        raise ValueError("--crop values must satisfy x>=0, y>=0, width>0, height>0")
    return x, y, w, h


def _transform_raster_image(
    src: Path,
    mime: str,
    crop: tuple[int, int, int, int] | None,
    max_width: int | None,
) -> tuple[bytes, str, bool, bool, str | None]:
    raw = src.read_bytes()
    if mime == "image/svg+xml" or (crop is None and max_width is None):
        return raw, mime, False, False, None

    width, _ = _image_dimensions(raw, mime)
    need_resize = max_width is not None and (width is None or width > max_width)
    if crop is None and not need_resize:
        return raw, mime, False, False, None

    # Prefer Pillow if installed; otherwise use macOS `sips` when available.
    try:
        from PIL import Image  # type: ignore

        with Image.open(src) as img:
            cropped = False
            resized = False
            if crop is not None:
                x, y, w, h = crop
                img = img.crop((x, y, x + w, y + h))
                cropped = True
            if max_width is not None and img.width > max_width:
                new_h = max(1, round(img.height * (max_width / img.width)))
                img = img.resize((max_width, new_h))
                resized = True
            with tempfile.NamedTemporaryFile(suffix=src.suffix.lower() or ".png", delete=False) as tf:
                tmp_path = Path(tf.name)
            try:
                img.save(tmp_path)
                return tmp_path.read_bytes(), mime, cropped, resized, None
            finally:
                tmp_path.unlink(missing_ok=True)
    except ImportError:
        pass

    sips = shutil.which("sips")
    if sips and mime in ("image/png", "image/jpeg"):
        with tempfile.TemporaryDirectory(prefix="mockup-first-img-") as td:
            work = Path(td) / f"work{src.suffix.lower()}"
            shutil.copy2(src, work)
            cropped = False
            resized = False
            if crop is not None:
                x, y, w, h = crop
                proc = subprocess.run(
                    [sips, "--cropOffset", str(y), str(x), "--cropToHeightWidth", str(h), str(w), str(work)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                if proc.returncode != 0:
                    return raw, mime, False, False, f"sips crop failed: {proc.stderr.decode('utf-8', errors='replace').strip()}"
                cropped = True
            if need_resize and max_width is not None:
                proc = subprocess.run(
                    [sips, "--resampleWidth", str(max_width), str(work)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                if proc.returncode != 0:
                    return raw, mime, cropped, False, f"sips resize failed: {proc.stderr.decode('utf-8', errors='replace').strip()}"
                resized = True
            return work.read_bytes(), mime, cropped, resized, None

    return raw, mime, False, False, "Neither Pillow nor macOS sips available; returning original image unchanged."


def _cmd_embed_image(args: argparse.Namespace) -> int:
    src = Path(args.file).expanduser().resolve()
    if not src.is_file():
        sys.stderr.write(f"Error: image file not found: {src}\n")
        return _emit({"ok": False, "error": f"Image file not found: {src}"}, 2)

    mime = MIME_BY_EXT.get(src.suffix.lower())
    if not mime:
        sys.stderr.write(f"Error: unsupported image extension '{src.suffix}'. Supported: {', '.join(sorted(MIME_BY_EXT))}\n")
        return _emit({"ok": False, "error": f"Unsupported image extension: {src.suffix}"}, 2)

    crop = None
    if args.crop:
        try:
            crop = _parse_crop(args.crop)
        except ValueError as exc:
            sys.stderr.write(f"Error: {exc}\n")
            return _emit({"ok": False, "error": str(exc)}, 2)

    data, mime, cropped, resized, note = _transform_raster_image(src, mime, crop, args.max_width)
    width, height = _image_dimensions(data, mime)

    if len(data) > args.max_bytes:
        msg = (
            f"Encoded image is {len(data)} bytes, exceeding --max-bytes ({args.max_bytes}). "
            "Pass a smaller --max-width or --crop to stay within inline mockup budgets."
        )
        sys.stderr.write(f"Error: {msg}\n")
        return _emit({"ok": False, "error": msg, "bytes": len(data), "width": width, "height": height}, 2)

    b64 = base64.b64encode(data).decode("ascii")
    data_uri = f"data:{mime};base64,{b64}"

    if args.raw:
        sys.stdout.write(data_uri + "\n")
        return 0

    payload: dict[str, Any] = {
        "ok": True,
        "source": str(src),
        "mime": mime,
        "width": width,
        "height": height,
        "bytes": len(data),
        "data_uri_bytes": len(data_uri),
        "cropped": cropped,
        "resized": resized,
        "data_uri": data_uri,
    }
    if note:
        payload["note"] = note
    return _emit(payload, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect project design context (read-only) and prepare compact screenshot data URIs for in-situ mockups."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan project tokens, fonts, layouts, chrome, and component mount locations")
    p_scan.add_argument("--repo", default=".", help="Path to the project root (default: .)")
    p_scan.add_argument("--focus", default=None, help="Component name, file path, or keyword to trace where it mounts")
    p_scan.add_argument("--check-servers", action="store_true", help="Probe common localhost dev ports (50ms timeout)")
    p_scan.add_argument("--max-tokens", type=int, default=60, help="Max CSS variables to report per theme (default: 60)")

    p_img = sub.add_parser("embed-image", help="Encode (and optionally crop/resize) a screenshot into a self-contained data: URI")
    p_img.add_argument("--file", required=True, help="Path to local PNG, JPEG, WebP, GIF, or SVG file")
    p_img.add_argument("--max-width", type=int, default=960, help="Downscale raster images wider than this (default: 960; 0 disables)")
    p_img.add_argument("--crop", default=None, help="Optional crop rectangle x,y,width,height in pixels")
    p_img.add_argument("--max-bytes", type=int, default=450000, help="Maximum raw image bytes before base64 (default: 450000)")
    p_img.add_argument("--raw", action="store_true", help="Print only the data: URI string instead of JSON")

    args = parser.parse_args(argv)
    if args.command == "scan":
        return _cmd_scan(args)
    if args.max_width == 0:
        args.max_width = None
    return _cmd_embed_image(args)


if __name__ == "__main__":
    raise SystemExit(main())
