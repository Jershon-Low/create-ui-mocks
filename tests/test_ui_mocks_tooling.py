import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "skills" / "create-ui-mocks"
CANVAS_SHELL = SKILL_DIR / "assets" / "canvas-shell.html"
RENDER_SCRIPT = SKILL_DIR / "scripts" / "render_mock.py"

ALLOWED_EXTERNAL_PREFIXES = (
    "https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js",
    "http://www.w3.org/2000/svg",
    "https://www.w3.org/2000/svg",
)


class TestUiMocksTooling(unittest.TestCase):
    def test_canvas_shell_exists_and_is_csp_safe(self):
        self.assertTrue(CANVAS_SHELL.exists(), f"Missing {CANVAS_SHELL}")
        html = CANVAS_SHELL.read_text(encoding="utf-8")

        urls = re.findall(r"""https?://[^\s"'<>)]+""", html)
        disallowed = [
            u for u in urls if not any(u.startswith(ok) for ok in ALLOWED_EXTERNAL_PREFIXES)
        ]
        self.assertEqual(disallowed, [], f"Found disallowed external URLs: {disallowed}")
        self.assertIn("tailwindcss.min.js", html)

    def test_canvas_overview_pan_zoom_and_click_into_interactive_mode(self):
        self.assertTrue(CANVAS_SHELL.exists(), f"Missing {CANVAS_SHELL}")
        console_errors = []
        page_errors = []

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(CANVAS_SHELL.as_uri(), wait_until="domcontentloaded")
            page.wait_for_selector("[data-studio-root]")

            # Starts in canvas overview mode
            self.assertEqual(page.get_attribute("[data-studio-root]", "data-mode"), "canvas")
            artboards = page.locator("[data-artboard]")
            self.assertGreaterEqual(artboards.count(), 2)

            # Zoom controls work in canvas mode
            initial_zoom = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            page.click('[data-action="zoom-in"]')
            zoomed_in = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            self.assertGreater(zoomed_in, initial_zoom)

            page.click('[data-action="zoom-out"]')
            zoomed_out = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            self.assertLess(zoomed_out, zoomed_in)

            page.click('[data-action="fit"]')
            fitted_zoom = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            self.assertGreaterEqual(fitted_zoom, 0.1)
            self.assertLessEqual(fitted_zoom, 2.0)

            # Pan drag updates canvas pan offset
            pan_before = (
                float(page.get_attribute("[data-studio-root]", "data-pan-x")),
                float(page.get_attribute("[data-studio-root]", "data-pan-y")),
            )
            stage_box = page.locator("[data-canvas-stage]").bounding_box()
            start_x = stage_box["x"] + 20
            start_y = stage_box["y"] + 20
            page.mouse.move(start_x, start_y)
            page.mouse.down()
            page.mouse.move(start_x + 120, start_y + 80, steps=5)
            page.mouse.up()
            pan_after = (
                float(page.get_attribute("[data-studio-root]", "data-pan-x")),
                float(page.get_attribute("[data-studio-root]", "data-pan-y")),
            )
            self.assertNotEqual(pan_before, pan_after)

            # Click an artboard to enter 1:1 interactive focus mode
            first_id = artboards.first.get_attribute("data-artboard")
            artboards.first.click()
            self.assertEqual(page.get_attribute("[data-studio-root]", "data-mode"), "focus")
            self.assertEqual(
                page.get_attribute("[data-studio-root]", "data-active-artboard"), first_id
            )

            # In focus mode, zoom controls allow zooming in/out on the focused page
            focus_zoom_before = float(
                page.get_attribute("[data-studio-root]", "data-focus-zoom")
            )
            page.click('[data-action="zoom-in"]')
            focus_zoom_after = float(
                page.get_attribute("[data-studio-root]", "data-focus-zoom")
            )
            self.assertGreater(focus_zoom_after, focus_zoom_before)

            # Clicking an in-mock navigation tab switches the active artboard live
            second_id = artboards.nth(1).get_attribute("data-artboard")
            page.locator(
                f'[data-artboard="{first_id}"] [data-nav-target="{second_id}"]'
            ).first.click()
            self.assertEqual(
                page.get_attribute("[data-studio-root]", "data-active-artboard"), second_id
            )

            # Theme toggle switches mock theme light <-> dark
            theme_before = page.get_attribute("[data-studio-root]", "data-mock-theme")
            page.click('[data-action="toggle-theme"]')
            theme_after = page.get_attribute("[data-studio-root]", "data-mock-theme")
            self.assertNotEqual(theme_after, theme_before)
            self.assertIn(theme_after, ("light", "dark"))

            # Navigate back to overview to test its state views (including Tailwind .flex on error)
            page.locator(
                f'[data-artboard="{second_id}"] [data-nav-target="{first_id}"]'
            ).first.click()
            self.assertEqual(
                page.get_attribute("[data-studio-root]", "data-active-artboard"), first_id
            )

            # In populated state, inactive state views (even with Tailwind .flex) MUST be hidden
            self.assertTrue(
                page.locator('[data-artboard="overview"] [data-state-view="populated"]').is_visible()
            )
            self.assertFalse(
                page.locator('[data-artboard="overview"] [data-state-view="error"]').is_visible()
            )

            # State selector switches UI states (populated/loading/empty/error)
            page.select_option('[data-action="select-state"]', "empty")
            self.assertEqual(
                page.get_attribute("[data-studio-root]", "data-mock-state"), "empty"
            )
            self.assertTrue(
                page.locator('[data-artboard="overview"] [data-state-view="empty"]').is_visible()
            )
            self.assertFalse(
                page.locator('[data-artboard="overview"] [data-state-view="populated"]').is_visible()
            )

            page.select_option('[data-action="select-state"]', "error")
            self.assertTrue(
                page.locator('[data-artboard="overview"] [data-state-view="error"]').is_visible()
            )
            self.assertEqual(
                page.locator('[data-artboard="overview"] [data-state-view="error"]').evaluate(
                    "el => getComputedStyle(el).display"
                ),
                "flex",
            )

            # Escape returns to canvas overview
            page.keyboard.press("Escape")
            self.assertEqual(page.get_attribute("[data-studio-root]", "data-mode"), "canvas")

            browser.close()

        self.assertEqual(console_errors, [], f"Console errors: {console_errors}")
        self.assertEqual(page_errors, [], f"Page errors: {page_errors}")

    def test_render_mock_script_outputs_screenshots_and_clean_audit(self):
        self.assertTrue(RENDER_SCRIPT.exists(), f"Missing {RENDER_SCRIPT}")
        self.assertTrue(CANVAS_SHELL.exists(), f"Missing {CANVAS_SHELL}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(CANVAS_SHELL), "--out", str(tmp_path)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}")

            overview = tmp_path / "canvas-overview.png"
            self.assertTrue(overview.exists())
            self.assertGreater(overview.stat().st_size, 1000)

            audit_path = tmp_path / "audit.json"
            self.assertTrue(audit_path.exists())
            audit = json.loads(audit_path.read_text(encoding="utf-8"))

            self.assertGreaterEqual(audit["artboardCount"], 2)
            self.assertEqual(audit["unauthorizedExternalUrls"], [])
            self.assertEqual(audit["consoleErrors"], [])
            self.assertEqual(audit["pageErrors"], [])
            self.assertGreaterEqual(len(audit["screenshots"]), 3)
            self.assertTrue(audit["passed"], f"Audit unexpectedly failed: {audit}")

    def test_render_mock_script_catches_csp_tiny_text_and_overflow_defects(self):
        self.assertTrue(RENDER_SCRIPT.exists(), f"Missing {RENDER_SCRIPT}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_html = tmp_path / "bad-mock.html"
            bad_html.write_text(
                """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter&display=swap">
</head>
<body>
  <div data-studio-root data-mode="canvas" data-mock-theme="light" data-mock-state="populated">
    <section data-artboard="home" data-artboard-title="Home" style="width: 390px; overflow-x: auto;">
      <p style="font-size: 9px;">Tiny unreadable caption</p>
      <div style="width: 1200px; height: 40px;">Wide overflowing bar</div>
    </section>
  </div>
</body>
</html>""",
                encoding="utf-8",
            )

            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(bad_html), "--out", str(out_dir)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertFalse(audit["passed"])
            self.assertTrue(
                any("fonts.googleapis.com" in u for u in audit["unauthorizedExternalUrls"])
            )
            self.assertGreaterEqual(len(audit["tinyText"]), 1)
            self.assertGreaterEqual(len(audit["overflowArtboards"]), 1)

    def test_skill_md_meets_agentskills_spec_portability_and_style_first_gate(self):
        skill_path = SKILL_DIR / "SKILL.md"
        self.assertTrue(skill_path.exists(), f"Missing {skill_path}")
        skill_md = skill_path.read_text(encoding="utf-8")

        match = re.match(r"^---\n(.*?)\n---\n", skill_md, re.DOTALL)
        self.assertIsNotNone(match, "SKILL.md must start with YAML frontmatter")
        fm = match.group(1)

        keys = re.findall(r"^([a-zA-Z0-9_-]+):", fm, re.MULTILINE)
        allowed_spec_keys = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
        self.assertTrue(set(keys).issubset(allowed_spec_keys), f"Non-spec frontmatter keys: {keys}")
        self.assertIn("name", keys)
        self.assertIn("description", keys)
        self.assertIn("name: create-ui-mocks", fm)
        self.assertLessEqual(len(fm), 1024)

        # Cross-agent portable phrasing
        self.assertIn("image-viewing tool", skill_md)

        # Style mocks rendered and locked BEFORE main pages
        self.assertIn("Stage 2: Style Mocks & Theme Lock", skill_md)
        self.assertIn("Stage 3: Build the Full Multi-Page Canvas Artifact", skill_md)
        self.assertLess(
            skill_md.index("Stage 2: Style Mocks & Theme Lock"),
            skill_md.index("Stage 3: Build the Full Multi-Page Canvas Artifact"),
        )

    def test_render_mock_allow_external_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ext_html = tmp_path / "ext-mock.html"
            ext_html.write_text(
                """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
</head>
<body>
  <div data-studio-root data-mode="canvas" data-mock-theme="light" data-mock-state="populated">
    <section data-artboard="home" data-artboard-title="Home" style="width: 600px; height: 400px;">
      <p style="font-size: 16px;">Portable preview — <a href="https://example.com">reference</a></p>
    </section>
  </div>
</body>
</html>""",
                encoding="utf-8",
            )
            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    str(ext_html),
                    "--out",
                    str(out_dir),
                    "--allow-external",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertEqual(audit["unauthorizedExternalUrls"], [])
            self.assertTrue(audit["passed"], f"Expected pass with --allow-external: {audit}")


if __name__ == "__main__":
    unittest.main()
