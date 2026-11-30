"""Unit and integration tests for mockup-first scripts and Agent Skills spec compliance."""

from __future__ import annotations

import base64
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "skills" / "mockup-first"
GUARD_PY = SKILL_DIR / "scripts" / "guard.py"
INSPECT_PY = SKILL_DIR / "scripts" / "inspect_context.py"
PRESENT_PY = SKILL_DIR / "scripts" / "present.py"
SKILL_MD = SKILL_DIR / "SKILL.md"


def run_py(script: Path, args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        input=stdin_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )


def make_tiny_png(width: int = 8, height: int = 6) -> bytes:
    """Create a valid minimal RGB PNG purely with stdlib zlib/struct."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = b"".join(b"\x00" + b"\x10\x80\xf0" * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw_rows))
        + chunk(b"IEND", b"")
    )


class TestSkillSpecCompliance(unittest.TestCase):
    def test_frontmatter_meets_agentskills_spec(self) -> None:
        raw = SKILL_MD.read_text(encoding="utf-8")
        self.assertTrue(raw.startswith("---\n"), "SKILL.md must start with YAML frontmatter")
        parts = raw.split("\n---\n", 1)
        self.assertEqual(len(parts), 2, "SKILL.md must have closing --- delimiter")
        fm_block, body = parts[0][4:], parts[1]

        # Ensure only official agentskills.io top-level keys appear.
        allowed_keys = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
        top_keys = []
        for line in fm_block.splitlines():
            if not line.strip() or line.startswith("#") or line[0].isspace():
                continue
            key = line.split(":", 1)[0].strip()
            top_keys.append(key)
        for key in top_keys:
            self.assertIn(key, allowed_keys, f"Unexpected non-standard frontmatter key: {key}")

        # Validate name matches directory and spec regex (no leading/trailing/double hyphens).
        name_match = re.search(r"^name:\s*(\S+)\s*$", fm_block, re.MULTILINE)
        self.assertIsNotNone(name_match)
        name = name_match.group(1)
        self.assertEqual(name, SKILL_DIR.name)
        self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)
        self.assertNotIn("claude", name)
        self.assertNotIn("anthropic", name)

        # Validate description length (<= 1024 chars) and compatibility (<= 500 chars).
        desc_match = re.search(r"^description:\s*>-\n((?:  .+\n)+)", fm_block, re.MULTILINE)
        self.assertIsNotNone(desc_match, "Expected folded description scalar")
        desc = " ".join(line.strip() for line in desc_match.group(1).splitlines())
        self.assertGreater(len(desc), 40)
        self.assertLessEqual(len(desc), 1024)

        compat_match = re.search(r"^compatibility:\s*(.+)$", fm_block, re.MULTILINE)
        if compat_match:
            self.assertLessEqual(len(compat_match.group(1).strip()), 500)

        # Body stays well under 500 lines per best practices.
        self.assertLess(len(raw.splitlines()), 250)
        # All linked relative references exist.
        for ref in re.findall(r"\]\((references/[^)]+|assets/[^)]+|scripts/[^)]+)\)", body):
            self.assertTrue((SKILL_DIR / ref).is_file(), f"Missing linked skill file: {ref}")

    def test_native_host_contracts_cover_all_four_desktop_hosts(self) -> None:
        native_md = (SKILL_DIR / "references" / "host-native.md").read_text(encoding="utf-8")
        expected_markers = [
            "mcp__visualize__show_widget",
            "mcp__visualize__read_me",
            "\ue200visualize\ue202",
            ".viz-carousel",
            "<agent-embed",
            "ArtifactMetadata",
            "<cursor-content",
            "CURSOR_AGENT_STORE_FILES_DIR",
        ]
        for marker in expected_markers:
            self.assertIn(marker, native_md, f"Missing native host contract marker in host-native.md: {marker}")

    def test_all_bundled_scripts_support_help(self) -> None:
        for script in (GUARD_PY, INSPECT_PY, PRESENT_PY):
            res = run_py(script, ["--help"])
            self.assertEqual(res.returncode, 0, f"{script.name} --help failed: {res.stderr}")
            self.assertIn("usage:", res.stdout.lower())


class TestGuardScript(unittest.TestCase):
    def _init_repo(self, tmp: Path) -> Path:
        repo = tmp / "sample-repo"
        repo.mkdir()
        git(repo, "init")
        git(repo, "config", "user.email", "test@example.com")
        git(repo, "config", "user.name", "Test User")
        (repo / "index.html").write_text("<h1>Hello</h1>\n", encoding="utf-8")
        git(repo, "add", "index.html")
        git(repo, "commit", "-m", "init")
        return repo

    def test_clean_repo_unchanged_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = self._init_repo(tmp)
            state_dir = tmp / "state"
            s = run_py(GUARD_PY, ["snapshot", "--repo", str(repo), "--token", "card", "--state-dir", str(state_dir)])
            self.assertEqual(s.returncode, 0, s.stderr)
            self.assertFalse(json.loads(s.stdout)["dirty_baseline"])

            v = run_py(GUARD_PY, ["verify", "--repo", str(repo), "--token", "card", "--state-dir", str(state_dir)])
            self.assertEqual(v.returncode, 0, v.stdout)
            self.assertTrue(json.loads(v.stdout)["unchanged"])

    def test_dirty_repo_unchanged_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = self._init_repo(tmp)
            state_dir = tmp / "state"
            (repo / "index.html").write_text("<h1>WIP</h1>\n", encoding="utf-8")
            (repo / "notes.txt").write_text("existing untracked\n", encoding="utf-8")

            s = run_py(GUARD_PY, ["snapshot", "--repo", str(repo), "--token", "wip", "--state-dir", str(state_dir)])
            self.assertEqual(s.returncode, 0)
            self.assertTrue(json.loads(s.stdout)["dirty_baseline"])

            v = run_py(GUARD_PY, ["verify", "--repo", str(repo), "--token", "wip", "--state-dir", str(state_dir)])
            self.assertEqual(v.returncode, 0, v.stdout)
            self.assertTrue(json.loads(v.stdout)["unchanged"])

    def test_tracked_or_untracked_mutation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = self._init_repo(tmp)
            state_dir = tmp / "state"
            run_py(GUARD_PY, ["snapshot", "--repo", str(repo), "--token", "mut", "--state-dir", str(state_dir)])

            (repo / "stray.html").write_text("<div>oops</div>", encoding="utf-8")
            v = run_py(GUARD_PY, ["verify", "--repo", str(repo), "--token", "mut", "--state-dir", str(state_dir)])
            self.assertEqual(v.returncode, 1)
            payload = json.loads(v.stdout)
            self.assertFalse(payload["unchanged"])
            self.assertTrue(any("stray.html" in c for c in payload["changes"]))

    def test_non_git_directory_skips_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plain = Path(td) / "plain"
            plain.mkdir()
            s = run_py(GUARD_PY, ["snapshot", "--repo", str(plain), "--token", "nogit"])
            self.assertEqual(s.returncode, 0)
            payload = json.loads(s.stdout)
            self.assertFalse(payload["git"])
            self.assertTrue(payload["skipped"])


class TestInspectContextScript(unittest.TestCase):
    def test_scan_extracts_tokens_layout_and_parent_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "web-app"
            (repo / "src" / "app").mkdir(parents=True)
            (repo / "src" / "components").mkdir(parents=True)
            (repo / "package.json").write_text(
                json.dumps({"dependencies": {"next": "15.0.0", "tailwindcss": "^4.0.0", "framer-motion": "^11.0.0"}}),
                encoding="utf-8",
            )
            (repo / "src" / "app" / "globals.css").write_text(
                ":root { --bg: #ffffff; --accent: #b45309; font-family: Inter, sans-serif; }\n"
                ".dark { --bg: #000000; --accent: #d9781f; }\n"
                ".container { max-width: 760px; }\n",
                encoding="utf-8",
            )
            (repo / "src" / "app" / "layout.tsx").write_text(
                'import { Inter } from "next/font/google";\n'
                'export default function Layout({ children }) { return <main className="max-w-3xl mx-auto">{children}</main>; }\n',
                encoding="utf-8",
            )
            (repo / "src" / "components" / "Navbar.tsx").write_text("export function Navbar() { return <nav />; }\n", encoding="utf-8")
            (repo / "src" / "components" / "ReleaseCard.tsx").write_text("export function ReleaseCard() { return <article />; }\n", encoding="utf-8")
            (repo / "src" / "app" / "page.tsx").write_text(
                'import { ReleaseCard } from "../components/ReleaseCard";\n'
                "export default function Home() { return <section><ReleaseCard /></section>; }\n",
                encoding="utf-8",
            )
            # Hidden worktrees / build outputs should be ignored.
            (repo / ".claude" / "worktrees" / "old" / "src").mkdir(parents=True)
            (repo / ".claude" / "worktrees" / "old" / "src" / "ReleaseCard.tsx").write_text("export {}\n", encoding="utf-8")
            (repo / ".open-next" / "assets").mkdir(parents=True)
            (repo / ".open-next" / "assets" / "chunk.css").write_text(":root { --stale: #f00; }\n", encoding="utf-8")

            res = run_py(INSPECT_PY, ["scan", "--repo", str(repo), "--focus", "ReleaseCard"])
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertIn("Next.js", payload["stack"]["frameworks"])
            self.assertEqual(payload["theme"]["css_variables"]["light"]["--accent"], "#b45309")
            self.assertNotIn("--stale", payload["theme"]["css_variables"]["light"])
            self.assertEqual(payload["theme"]["css_variables"]["dark"]["--bg"], "#000000")
            self.assertIn("src/app/layout.tsx", payload["layout"]["root_layouts"])
            self.assertIn("max-w-3xl", payload["layout"]["container_widths"])
            self.assertIn("760px", payload["layout"]["container_widths"])
            self.assertEqual(payload["focus"]["matched_files"], ["src/components/ReleaseCard.tsx"])
            self.assertIn("src/app/page.tsx", payload["focus"]["mounted_in"])

    def test_embed_image_encodes_png_with_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "section.png"
            img.write_bytes(make_tiny_png(12, 8))

            res = run_py(INSPECT_PY, ["embed-image", "--file", str(img), "--max-width", "960"])
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["mime"], "image/png")
            self.assertEqual(payload["width"], 12)
            self.assertEqual(payload["height"], 8)
            self.assertTrue(payload["data_uri"].startswith("data:image/png;base64,"))
            decoded = base64.b64decode(payload["data_uri"].split(",", 1)[1])
            self.assertEqual(decoded[:8], b"\x89PNG\r\n\x1a\n")

    def test_embed_image_enforces_max_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "tiny.png"
            img.write_bytes(make_tiny_png(8, 6))
            res = run_py(INSPECT_PY, ["embed-image", "--file", str(img), "--max-bytes", "10"])
            self.assertEqual(res.returncode, 2)
            self.assertFalse(json.loads(res.stdout)["ok"])
            self.assertIn("exceeding --max-bytes", res.stderr)


class TestPresentScript(unittest.TestCase):
    def test_freeform_html_stdin_writes_outside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = tmp / "my-app"
            repo.mkdir()
            git(repo, "init")
            cache = tmp / "cache"

            html_doc = "<!doctype html><html><body><h1>Freeform Mockup</h1></body></html>\n"
            res = run_py(
                PRESENT_PY,
                ["--repo", str(repo), "--slug", "hero-card", "--cache-dir", str(cache), "--no-open", "--stdin"],
                stdin_text=html_doc,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertNotIn("warnings", payload)
            out_path = Path(payload["path"])
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.read_text(encoding="utf-8"), html_doc)
            self.assertTrue(payload["file_url"].startswith("file://"))

    def test_freeform_html_warns_on_external_cdn(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cache = tmp / "cache"
            html_doc = '<!doctype html><script src="https://cdn.example.com/lib.js"></script><p>hi</p>'
            res = run_py(
                PRESENT_PY,
                ["--repo", str(tmp), "--slug", "cdn-check", "--cache-dir", str(cache), "--no-open", "--stdin"],
                stdin_text=html_doc,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertTrue(any("External <script" in w for w in payload.get("warnings", [])))

    def test_gallery_spec_supports_in_situ_context_baseline_and_escaping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cache = tmp / "cache"
            spec = {
                "title": "Footer Ideas <Test>",
                "subtitle": "Real README palette",
                "context": {
                    "surfaceLight": "#ffffff",
                    "surfaceDark": "#0d1117",
                    "maxWidth": "760px",
                    "beforeHtml": "<nav>More projects</nav>",
                },
                "controls": {"theme": True, "widths": [375, 768], "zoom": [1, 2], "speed": True},
                "options": [
                    {"id": "Current", "name": "Existing", "baseline": True, "html": "<div>Old</div>"},
                    {"id": "A", "name": "Slip", "summary": "Taped slip", "html": "<div>A</div><script>console.log(1)</script>"},
                    {"id": "B", "name": "Stamp", "summary": "Postmark", "html": "<div>B</div>"},
                ],
            }
            res = run_py(
                PRESENT_PY,
                ["--repo", str(tmp), "--slug", "footer", "--cache-dir", str(cache), "--no-open", "--spec-stdin"],
                stdin_text=json.dumps(spec),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            out_text = Path(payload["path"]).read_text(encoding="utf-8")
            self.assertIn("Footer Ideas &lt;Test&gt;", out_text)
            self.assertIn("mf-context-slice", out_text)
            self.assertIn("mockup:replay", out_text)
            self.assertIn("In Page", out_text)
            # Ensure embedded JSON escaped </script> so it cannot break the script tag.
            self.assertNotIn("console.log(1)</script>", out_text)
            self.assertIn("console.log(1)<\\/script>", out_text)

    def test_refuses_writing_inside_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = tmp / "guarded-repo"
            repo.mkdir()
            git(repo, "init")
            res = run_py(
                PRESENT_PY,
                ["--repo", str(repo), "--slug", "bad", "--cache-dir", str(repo / "out"), "--no-open", "--stdin"],
                stdin_text="<!doctype html><p>nope</p>",
            )
            self.assertEqual(res.returncode, 2)
            self.assertFalse(json.loads(res.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
