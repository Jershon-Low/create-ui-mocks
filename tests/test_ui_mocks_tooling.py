import importlib.util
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
ASSEMBLE_SCRIPT = SKILL_DIR / "scripts" / "assemble_canvas.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


render_mock_mod = _load_module("render_mock", RENDER_SCRIPT)
assemble_canvas_mod = _load_module("assemble_canvas", ASSEMBLE_SCRIPT)


class TestUiMocksTooling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._pw_cm = sync_playwright()
        cls._pw = cls._pw_cm.__enter__()
        cls._browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls._browser.close()
        cls._pw_cm.__exit__(None, None, None)

    def test_canvas_shell_exists_and_is_csp_safe(self):
        self.assertTrue(CANVAS_SHELL.exists(), f"Missing {CANVAS_SHELL}")
        html = CANVAS_SHELL.read_text(encoding="utf-8")

        disallowed = render_mock_mod.scan_unauthorized_urls(html)
        self.assertEqual(disallowed, [], f"Found disallowed external URLs: {disallowed}")
        self.assertIn("tailwindcss.min.js", html)

    def test_canvas_overview_pan_zoom_and_click_into_interactive_mode(self):
        self.assertTrue(CANVAS_SHELL.exists(), f"Missing {CANVAS_SHELL}")
        console_errors = []
        page_errors = []

        page = self._browser.new_page(viewport={"width": 1440, "height": 900})
        try:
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
        finally:
            page.close()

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

        # Stage 2 asks mobile vs web (or both) when locking styles
        stage2_slice = skill_md[
            skill_md.index("Stage 2: Style Mocks & Theme Lock") : skill_md.index(
                "Stage 3: Build the Full Multi-Page Canvas Artifact"
            )
        ].lower()
        self.assertIn("mobile", stage2_slice)
        self.assertIn("web", stage2_slice)

        # Independent critic subagent + bundled critic prompt
        critic_prompt = SKILL_DIR / "references" / "critic-prompt.md"
        self.assertTrue(critic_prompt.exists(), f"Missing {critic_prompt}")
        self.assertIn("critic-prompt.md", skill_md)

        # 4 rounds recommended + ask permission for more rounds if not confident
        self.assertIn("recommended", skill_md.lower())
        self.assertIn("permission", skill_md.lower())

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

    def test_mobile_toolbar_has_no_overflow_or_overlapping_controls(self):
        page = self._browser.new_page(
            viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
        )
        try:
            page.goto(CANVAS_SHELL.as_uri(), wait_until="domcontentloaded")
            page.wait_for_selector("[data-studio-root]")
            page.wait_for_timeout(150)

            metrics = page.evaluate(
                """() => {
                const vw = window.innerWidth;
                const bar = document.querySelector('.studio-toolbar');
                const visibleControls = Array.from(
                  document.querySelectorAll('.studio-toolbar button, .studio-toolbar select, .studio-zoom-group button')
                ).filter(el => {
                  const cs = getComputedStyle(el);
                  const r = el.getBoundingClientRect();
                  return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                }).map(el => {
                  const r = el.getBoundingClientRect();
                  return {
                    action: el.getAttribute('data-action') || el.textContent.trim(),
                    left: r.left, right: r.right, top: r.top, bottom: r.bottom,
                    w: r.width, h: r.height
                  };
                });

                const overlaps = [];
                for (let i = 0; i < visibleControls.length; i++) {
                  for (let j = i + 1; j < visibleControls.length; j++) {
                    const a = visibleControls[i], b = visibleControls[j];
                    const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                    const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                    if (ox > 1 && oy > 1) overlaps.push([a.action, b.action]);
                  }
                }
                const outOfBounds = visibleControls.filter(c => c.left < -1 || c.right > vw + 1);
                return {
                  vw,
                  barScrollW: bar.scrollWidth,
                  barClientW: bar.clientWidth,
                  overlaps,
                  outOfBounds,
                  controls: visibleControls,
                };
            }"""
            )

            self.assertLessEqual(
                metrics["barScrollW"],
                metrics["barClientW"] + 1,
                f"Mobile toolbar overflows horizontally: {metrics}",
            )
            self.assertEqual(metrics["overlaps"], [], f"Overlapping controls: {metrics['overlaps']}")
            self.assertEqual(metrics["outOfBounds"], [], f"Clipped controls: {metrics['outOfBounds']}")

            # Mobile options toggle reveals State & Theme controls cleanly within viewport
            toggle_btn = page.locator('[data-action="toggle-mobile-controls"]')
            self.assertTrue(toggle_btn.is_visible(), "Expected mobile options toggle button")
            toggle_btn.click()
            self.assertTrue(page.locator('[data-action="toggle-theme"]').is_visible())
            self.assertTrue(page.locator('[data-action="select-state"]').is_visible())

            theme_box = page.locator('[data-action="toggle-theme"]').bounding_box()
            self.assertGreaterEqual(theme_box["x"], 0)
            self.assertLessEqual(theme_box["x"] + theme_box["width"], 376)
        finally:
            page.close()

    def test_mobile_focus_mode_fits_viewport_without_left_clipping_and_zooms_cleanly(self):
        page = self._browser.new_page(
            viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
        )
        try:
            page.goto(CANVAS_SHELL.as_uri(), wait_until="domcontentloaded")
            page.wait_for_selector("[data-studio-root]")
            page.wait_for_timeout(150)

            # In mobile canvas overview, artboards should be readable (>25% zoom, not 15% slivers)
            canvas_zoom = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            self.assertGreaterEqual(
                canvas_zoom, 0.28, f"Mobile canvas overview artboards too tiny: {canvas_zoom}"
            )

            # Tap/click first artboard to enter interactive focus mode
            page.locator("[data-artboard]").first.click()
            page.wait_for_timeout(120)
            self.assertEqual(page.get_attribute("[data-studio-root]", "data-mode"), "focus")

            # Should auto-fit the 1080px desktop board into 375px mobile width without negative left clipping
            fit_metrics = page.evaluate(
                """() => {
                const card = document.querySelector('.artboard-shell.is-focused .artboard-card');
                const r = card.getBoundingClientRect();
                return { left: r.left, right: r.right, width: r.width, vw: window.innerWidth };
            }"""
            )
            self.assertGreaterEqual(fit_metrics["left"], -1, f"Left clipped: {fit_metrics}")
            self.assertLessEqual(fit_metrics["right"], 376, f"Right clipped: {fit_metrics}")
            self.assertGreaterEqual(fit_metrics["width"], 300, f"Focus card double-shrunk: {fit_metrics}")

            # Zoom in multiple times past viewport width -> left edge must stay >= 0 (never unscrollable negative)
            for _ in range(5):
                page.click('[data-action="zoom-in"]')
            zoomed_metrics = page.evaluate(
                """() => {
                const stage = document.querySelector('[data-canvas-stage]');
                const card = document.querySelector('.artboard-shell.is-focused .artboard-card');
                const r = card.getBoundingClientRect();
                return {
                  left: r.left,
                  width: r.width,
                  stageScrollW: stage.scrollWidth,
                  stageClientW: stage.clientWidth,
                  focusZoom: parseFloat(document.querySelector('[data-studio-root]').getAttribute('data-focus-zoom'))
                };
            }"""
            )
            self.assertGreaterEqual(zoomed_metrics["left"], -1, f"Zoomed card left clipped negative: {zoomed_metrics}")
            self.assertGreater(zoomed_metrics["stageScrollW"], zoomed_metrics["stageClientW"])

            # Fit button resets back cleanly within mobile viewport
            page.click('[data-action="fit"]')
            after_fit = page.evaluate(
                """() => {
                const card = document.querySelector('.artboard-shell.is-focused .artboard-card');
                const r = card.getBoundingClientRect();
                return { left: r.left, right: r.right };
            }"""
            )
            self.assertGreaterEqual(after_fit["left"], -1)
            self.assertLessEqual(after_fit["right"], 376)
        finally:
            page.close()

    def test_mobile_two_finger_pinch_to_zoom(self):
        page = self._browser.new_page(
            viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
        )
        try:
            page.goto(CANVAS_SHELL.as_uri(), wait_until="domcontentloaded")
            page.wait_for_selector("[data-studio-root]")
            page.wait_for_timeout(150)

            zoom_before = float(page.get_attribute("[data-studio-root]", "data-zoom"))

            # Dispatch a 2-finger pinch-out gesture via PointerEvents on the stage
            page.evaluate(
                """() => {
                const stage = document.querySelector('[data-canvas-stage]');
                const emit = (target, type, id, x, y) => {
                  target.dispatchEvent(new PointerEvent(type, {
                    bubbles: true, cancelable: true, pointerId: id, pointerType: 'touch',
                    isPrimary: id === 1, button: 0, buttons: type === 'pointerup' ? 0 : 1,
                    clientX: x, clientY: y
                  }));
                };
                emit(stage, 'pointerdown', 1, 150, 400);
                emit(stage, 'pointerdown', 2, 225, 400);
                emit(window, 'pointermove', 1, 90, 400);
                emit(window, 'pointermove', 2, 285, 400);
                emit(window, 'pointerup', 1, 90, 400);
                emit(window, 'pointerup', 2, 285, 400);
            }"""
            )

            zoom_after = float(page.get_attribute("[data-studio-root]", "data-zoom"))
            self.assertGreater(
                zoom_after,
                zoom_before * 1.2,
                f"Expected pinch-out to increase canvas zoom: before={zoom_before}, after={zoom_after}",
            )
        finally:
            page.close()

    def test_render_mock_captures_mobile_states_and_verifies_nav_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(CANVAS_SHELL), "--out", str(tmp_path)],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}")

            self.assertTrue((tmp_path / "canvas-overview.png").exists())
            self.assertTrue((tmp_path / "canvas-overview-mobile.png").exists())
            self.assertTrue((tmp_path / "focus-overview-light-loading.png").exists())
            self.assertTrue((tmp_path / "focus-overview-light-empty.png").exists())
            self.assertTrue((tmp_path / "focus-overview-light-error.png").exists())

            audit = json.loads((tmp_path / "audit.json").read_text(encoding="utf-8"))
            self.assertTrue(audit.get("mobileToolbarOk"), f"Mobile toolbar check failed: {audit}")
            self.assertEqual(audit.get("brokenNavTargets"), [])
            self.assertGreaterEqual(audit.get("verifiedNavTransitions", 0), 2)
            self.assertEqual(audit.get("lowContrast"), [], f"Unexpected low contrast: {audit.get('lowContrast')}")
            self.assertEqual(audit.get("overlaps"), [], f"Unexpected overlaps: {audit.get('overlaps')}")
            self.assertTrue(audit["passed"], f"Expected clean audit on starter shell: {audit}")

    def test_render_mock_catches_low_contrast_overlaps_and_broken_nav_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_html = tmp_path / "defective-mock.html"
            bad_html.write_text(
                """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
</head>
<body>
  <div data-studio-root data-mode="canvas" data-mock-theme="light" data-mock-state="populated">
    <section data-artboard="home" data-artboard-title="Home" style="position: relative; width: 600px; height: 400px; background: #ffffff; color: #111111;">
      <p style="font-size: 14px; color: #cccccc; background: #ffffff;">Low contrast unreadable gray text</p>
      <button type="button" data-nav-target="missing-tab" style="position: absolute; left: 20px; top: 80px; width: 120px; height: 36px; background: #111111; color: #ffffff;">Broken Link</button>
      <button type="button" style="position: absolute; left: 40px; top: 86px; width: 120px; height: 36px; background: #111111; color: #ffffff;">Overlapping Button</button>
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
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertFalse(audit["passed"])
            self.assertGreaterEqual(len(audit.get("lowContrast", [])), 1, f"Missed low contrast: {audit}")
            self.assertGreaterEqual(len(audit.get("overlaps", [])), 1, f"Missed overlaps: {audit}")
            self.assertTrue(
                any(b.get("target") == "missing-tab" for b in audit.get("brokenNavTargets", [])),
                f"Missed broken nav target: {audit}",
            )

    def test_parallel_theming_reference_and_skill_contract(self):
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        designer_prompt_path = SKILL_DIR / "references" / "theme-designer-prompt.md"
        rubric_md = (SKILL_DIR / "references" / "critique-rubric.md").read_text(encoding="utf-8")
        self.assertTrue(designer_prompt_path.exists(), f"Missing {designer_prompt_path}")
        self.assertTrue(ASSEMBLE_SCRIPT.exists(), f"Missing {ASSEMBLE_SCRIPT}")
        designer_prompt = designer_prompt_path.read_text(encoding="utf-8")

        # Bundled resources & Stage 2 opt-in parallel theming contract in SKILL.md
        self.assertIn("references/theme-designer-prompt.md", skill_md)
        self.assertIn("scripts/assemble_canvas.py", skill_md)
        stage2_slice = skill_md[
            skill_md.index("Stage 2: Style Mocks & Theme Lock") : skill_md.index(
                "Stage 3: Build the Full Multi-Page Canvas Artifact"
            )
        ]
        stage2_lower = stage2_slice.lower()
        self.assertIn("4 parallel design agents", stage2_lower)
        self.assertIn("token", stage2_lower)
        self.assertIn("parity spec", stage2_lower)
        self.assertIn("orthogonal", stage2_lower)
        self.assertIn("fallback", stage2_lower)
        self.assertIn(".canvas-world.has-rows", stage2_slice)
        self.assertIn(".canvas-row", stage2_slice)
        self.assertIn("assemble_canvas.py", stage2_slice)
        self.assertIn("render_mock.py", stage2_slice)

        # Strict scoped fragment contract matching canvas-shell.html selectors
        self.assertIn('[data-studio-root][data-mock-theme="light"] [data-artboard=', designer_prompt)
        self.assertIn('[data-studio-root][data-mock-theme="dark"] [data-artboard=', designer_prompt)
        self.assertIn("<style data-artboard-style=", designer_prompt)
        self.assertIn('<section data-artboard="', designer_prompt)
        self.assertIn("data-nav-target", designer_prompt)
        self.assertIn('viewBox="0 0 24 24"', designer_prompt)
        self.assertIn("Stage 3/4", rubric_md)

    def test_four_parallel_scoped_style_tiles_merge_themes_and_render_cleanly(self):
        tiles = [
            {
                "id": "style-a",
                "title": "Style A — Warm Editorial",
                "light_bg": "#faf7f2",
                "light_bg_rgb": "rgb(250, 247, 242)",
                "light_surface": "#ffffff",
                "light_ink": "#1c1917",
                "light_muted": "#57534e",
                "light_accent": "#9a3412",
                "light_accent_ink": "#ffffff",
                "dark_bg": "#161210",
                "dark_bg_rgb": "rgb(22, 18, 16)",
                "dark_surface": "#221c18",
                "dark_ink": "#f5f0ea",
                "dark_muted": "#c2b8ae",
                "dark_accent": "#f08a65",
                "dark_accent_ink": "#161210",
            },
            {
                "id": "style-b",
                "title": "Style B — Swiss Technical",
                "light_bg": "#f4f6f9",
                "light_bg_rgb": "rgb(244, 246, 249)",
                "light_surface": "#ffffff",
                "light_ink": "#0f172a",
                "light_muted": "#475569",
                "light_accent": "#1d4ed8",
                "light_accent_ink": "#ffffff",
                "dark_bg": "#0d1320",
                "dark_bg_rgb": "rgb(13, 19, 32)",
                "dark_surface": "#162033",
                "dark_ink": "#f1f5f9",
                "dark_muted": "#b0bfd4",
                "dark_accent": "#7cb2ff",
                "dark_accent_ink": "#0d1320",
            },
            {
                "id": "style-c",
                "title": "Style C — Botanical Stone",
                "light_bg": "#f2f6f3",
                "light_bg_rgb": "rgb(242, 246, 243)",
                "light_surface": "#ffffff",
                "light_ink": "#13221a",
                "light_muted": "#3f574b",
                "light_accent": "#166534",
                "light_accent_ink": "#ffffff",
                "dark_bg": "#0f1914",
                "dark_bg_rgb": "rgb(15, 25, 20)",
                "dark_surface": "#17261f",
                "dark_ink": "#ecf5ef",
                "dark_muted": "#aac2b3",
                "dark_accent": "#6ee7a8",
                "dark_accent_ink": "#0f1914",
            },
            {
                "id": "style-d",
                "title": "Style D — Mineral Atelier",
                "light_bg": "#f7f4f8",
                "light_bg_rgb": "rgb(247, 244, 248)",
                "light_surface": "#ffffff",
                "light_ink": "#1f1626",
                "light_muted": "#584866",
                "light_accent": "#6d28d9",
                "light_accent_ink": "#ffffff",
                "dark_bg": "#17111e",
                "dark_bg_rgb": "rgb(23, 17, 30)",
                "dark_surface": "#241b2f",
                "dark_ink": "#f5f0fa",
                "dark_muted": "#c3b5d1",
                "dark_accent": "#c49bff",
                "dark_accent_ink": "#17111e",
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            frag_paths = []
            for t in tiles:
                tid = t["id"]
                frag_path = tmp_path / f"{tid}.html"
                frag_path.write_text(
                    f"""<style data-artboard-style="{tid}">
  [data-artboard="{tid}"],
  [data-studio-root][data-mock-theme="light"] [data-artboard="{tid}"] {{
    --mock-bg: {t["light_bg"]};
    --mock-surface: {t["light_surface"]};
    --mock-subtle: {t["light_bg"]};
    --mock-border: #d4d4d8;
    --mock-ink: {t["light_ink"]};
    --mock-ink-secondary: {t["light_muted"]};
    --mock-ink-muted: {t["light_muted"]};
    --mock-accent: {t["light_accent"]};
    --mock-accent-soft: {t["light_bg"]};
    --mock-accent-ink: {t["light_accent_ink"]};
    --mock-success: #166534;
    --mock-warning: #854d0e;
    --mock-danger: #991b1b;
    color-scheme: only light;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }}
  [data-studio-root][data-mock-theme="dark"] [data-artboard="{tid}"] {{
    --mock-bg: {t["dark_bg"]};
    --mock-surface: {t["dark_surface"]};
    --mock-subtle: {t["dark_bg"]};
    --mock-border: #3f3f46;
    --mock-ink: {t["dark_ink"]};
    --mock-ink-secondary: {t["dark_muted"]};
    --mock-ink-muted: {t["dark_muted"]};
    --mock-accent: {t["dark_accent"]};
    --mock-accent-soft: {t["dark_surface"]};
    --mock-accent-ink: {t["dark_accent_ink"]};
    --mock-success: #6ee7a8;
    --mock-warning: #facc15;
    --mock-danger: #fca5a5;
    color-scheme: only dark;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }}
  [data-artboard="{tid}"] .{tid}-card {{
    background: var(--mock-surface);
    border: 1px solid var(--mock-border);
    border-radius: 12px;
    padding: 20px;
  }}
</style>
<section
  data-artboard="{tid}"
  data-artboard-title="{t["title"]}"
  data-device="desktop"
  style="width: 1080px; min-height: 720px; background: var(--mock-bg); color: var(--mock-ink); padding: 28px; display: flex; flex-direction: column; gap: 20px;"
>
  <div style="display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--mock-border); padding-bottom: 14px;">
    <div style="display: flex; align-items: center; gap: 10px;">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="3" y="3" width="18" height="18" rx="3"></rect>
        <path d="M9 9h6v6H9z"></path>
      </svg>
      <span style="font-size: 16px; font-weight: 600;">{t["title"]}</span>
    </div>
    <nav style="display: flex; gap: 10px;" aria-label="{tid} tabs">
      <button type="button" aria-current="page" style="background: var(--mock-accent); color: var(--mock-accent-ink); padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 600; border: 0;">Overview</button>
      <button type="button" style="background: var(--mock-surface); color: var(--mock-ink); padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 500; border: 1px solid var(--mock-border);">Ledger</button>
    </nav>
  </div>
  <div class="{tid}-card">
    <label for="{tid}-filter" style="display: block; font-size: 13px; color: var(--mock-ink-muted); margin-bottom: 8px;">Shared Domain Vignette</label>
    <input id="{tid}-filter" type="text" value="Q4 Studio Retainer" readonly style="width: 320px; padding: 8px 12px; font-size: 14px; background: var(--mock-bg); color: var(--mock-ink); border: 1px solid var(--mock-border); border-radius: 8px;" />
    <p style="font-size: 24px; font-weight: 700; margin: 16px 0 4px;" class="tabular-nums">$42,800</p>
    <p style="font-size: 13px; color: var(--mock-ink-muted); margin: 0;">Accent token specimen: {t["light_accent"]} / {t["dark_accent"]}</p>
  </div>
</section>
""",
                    encoding="utf-8",
                )
                frag_paths.append(str(frag_path))

            merged_file = tmp_path / "demo-style-mocks.html"
            asm_proc = subprocess.run(
                [
                    sys.executable,
                    str(ASSEMBLE_SCRIPT),
                    *frag_paths,
                    "--title",
                    "Demo — Style Mocks",
                    "--out",
                    str(merged_file),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(asm_proc.returncode, 0, f"stderr: {asm_proc.stderr}\nstdout: {asm_proc.stdout}")

            # Verify CSS scoping, independent Light/Dark tokens, and 2x2 canvas layout in Playwright
            page = self._browser.new_page(viewport={"width": 1440, "height": 900})
            try:
                page.goto(merged_file.as_uri(), wait_until="domcontentloaded")
                page.wait_for_selector("[data-studio-root]")
                page.wait_for_timeout(150)

                option_vals = page.eval_on_selector_all(
                    '[data-action="select-artboard"] option',
                    "els => els.map(e => e.value)",
                )
                self.assertEqual(option_vals, ["style-a", "style-b", "style-c", "style-d"])

                boxes = page.evaluate(
                    """() => {
                    const out = {};
                    for (const id of ['style-a', 'style-b', 'style-c', 'style-d']) {
                      const r = document.querySelector(`[data-artboard="${id}"]`).getBoundingClientRect();
                      out[id] = { x: r.x, y: r.y };
                    }
                    return out;
                  }"""
                )
                self.assertLess(boxes["style-a"]["x"], boxes["style-b"]["x"])
                self.assertAlmostEqual(boxes["style-a"]["y"], boxes["style-b"]["y"], delta=4)
                self.assertLess(boxes["style-c"]["x"], boxes["style-d"]["x"])
                self.assertAlmostEqual(boxes["style-c"]["y"], boxes["style-d"]["y"], delta=4)
                self.assertGreater(boxes["style-c"]["y"], boxes["style-a"]["y"] + 100)

                light_styles = page.evaluate(
                    """() => {
                    const out = {};
                    for (const id of ['style-a', 'style-b', 'style-c', 'style-d']) {
                      const cs = getComputedStyle(document.querySelector(`[data-artboard="${id}"]`));
                      out[id] = { bg: cs.backgroundColor, accent: cs.getPropertyValue('--mock-accent').trim() };
                    }
                    return out;
                  }"""
                )
                for t in tiles:
                    self.assertEqual(light_styles[t["id"]]["bg"], t["light_bg_rgb"])
                    self.assertEqual(light_styles[t["id"]]["accent"], t["light_accent"])

                page.evaluate("() => window.MockStudio.setTheme('dark')")
                dark_styles = page.evaluate(
                    """() => {
                    const out = {};
                    for (const id of ['style-a', 'style-b', 'style-c', 'style-d']) {
                      const cs = getComputedStyle(document.querySelector(`[data-artboard="${id}"]`));
                      out[id] = { bg: cs.backgroundColor, accent: cs.getPropertyValue('--mock-accent').trim() };
                    }
                    return out;
                  }"""
                )
                for t in tiles:
                    self.assertEqual(dark_styles[t["id"]]["bg"], t["dark_bg_rgb"])
                    self.assertEqual(dark_styles[t["id"]]["accent"], t["dark_accent"])
                    self.assertNotEqual(dark_styles[t["id"]]["bg"], light_styles[t["id"]]["bg"])

                page.evaluate("() => window.MockStudio.focus('style-c')")
                self.assertEqual(page.get_attribute("[data-studio-root]", "data-mode"), "focus")
                self.assertEqual(
                    page.get_attribute("[data-studio-root]", "data-active-artboard"), "style-c"
                )
            finally:
                page.close()

            # Single QA pass via render_mock.py --strict on assembled 4-tile canvas
            out_dir = tmp_path / "qa-out"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    str(merged_file),
                    "--out",
                    str(out_dir),
                    "--strict",
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertTrue(audit["passed"], f"Merged 4-tile audit failed: {audit}")
            self.assertEqual(audit["artboardCount"], 4)
            self.assertEqual(audit["artboards"], ["style-a", "style-b", "style-c", "style-d"])
            self.assertEqual(audit["cssIsolationViolations"], [])
            self.assertEqual(audit["duplicateIds"], [])
            self.assertEqual(audit["duplicateArtboards"], [])
            self.assertEqual(audit["shellMismatches"], [])
            self.assertEqual(audit["tinyTargets"], [])
            self.assertEqual(audit["emptySvgs"], [])
            self.assertEqual(audit["lowContrast"], [])
            self.assertEqual(audit["overlaps"], [])
            self.assertEqual(audit["brokenNavTargets"], [])
            self.assertEqual(audit["unauthorizedExternalUrls"], [])
            self.assertTrue(audit["mobileToolbarOk"])
            self.assertTrue((out_dir / "canvas-overview.png").exists())
            self.assertTrue((out_dir / "canvas-overview-mobile.png").exists())
            for tid in ("style-a", "style-b", "style-c", "style-d"):
                self.assertTrue((out_dir / f"focus-{tid}-light.png").exists())
                self.assertTrue((out_dir / f"focus-{tid}-dark.png").exists())

    def test_assemble_canvas_validation_and_three_tile_fallback(self):
        template = CANVAS_SHELL.read_text(encoding="utf-8")

        # Markdown-fenced fragment parses cleanly
        fenced = """```html
<style data-artboard-style="style-a">
  [data-artboard="style-a"] { --mock-bg: #ffffff; }
</style>
<section data-artboard="style-a" data-artboard-title="Style A" data-device="mobile" style="width: 390px; min-height: 844px;">
  <p id="style-a-title">Hello</p>
</section>
```"""
        parsed_a = assemble_canvas_mod.parse_fragment(fenced, source="style-a.html")
        self.assertEqual(parsed_a.artboard_id, "style-a")
        self.assertEqual(parsed_a.badge, "Mobile · 390 × 844")

        # Rejects forbidden <script>, mismatched style/board IDs, unclosed <section>, extra closing </div>, and nested <style>
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.parse_fragment(
                '<style data-artboard-style="a"></style><section data-artboard="a"><script>alert(1)</script></section>'
            )
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.parse_fragment(
                '<style data-artboard-style="a"></style><section data-artboard="b"></section>'
            )
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.parse_fragment(
                '<style data-artboard-style="a"></style><section data-artboard="a"><div>unclosed'
            )
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.parse_fragment(
                '<style data-artboard-style="a"></style><section data-artboard="a"><div>ok</div></div></section>'
            )
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.parse_fragment(
                '<style data-artboard-style="a"></style><section data-artboard="a"><style>body{color:red}</style></section>'
            )

        # Rejects duplicate DOM IDs across fragments
        parsed_dup = assemble_canvas_mod.parse_fragment(
            '<style data-artboard-style="style-b"></style>'
            '<section data-artboard="style-b"><p id="style-a-title">Colliding ID</p></section>'
        )
        with self.assertRaises(assemble_canvas_mod.FragmentValidationError):
            assemble_canvas_mod.assemble_canvas(template, [parsed_a, parsed_dup], title="Dup Test")

        # 3-tile fallback with columns=2 produces .canvas-world.has-rows with two .canvas-row groups (2 + 1)
        parsed_b = assemble_canvas_mod.parse_fragment(
            '<style data-artboard-style="style-b"></style><section data-artboard="style-b" data-artboard-title="Style B"></section>'
        )
        parsed_c = assemble_canvas_mod.parse_fragment(
            '<style data-artboard-style="style-c"></style><section data-artboard="style-c" data-artboard-title="Style C"></section>'
        )
        merged_3 = assemble_canvas_mod.assemble_canvas(
            template, [parsed_a, parsed_b, parsed_c], title="Three Tiles", columns=2
        )
        self.assertIn('class="canvas-world has-rows"', merged_3)
        self.assertEqual(merged_3.count('<div class="canvas-row">'), 2)
        self.assertIn('data-active-artboard="style-a"', merged_3)

    def test_render_mock_strict_fails_on_tiny_targets_empty_svgs_and_both_mode_strip(self):
        template = CANVAS_SHELL.read_text(encoding="utf-8")
        # Desktop tile containing an embedded [data-device="mobile"] strip with a tiny 28x28 button + a 0x0 SVG
        frag = assemble_canvas_mod.parse_fragment(
            """<style data-artboard-style="both-a">
  [data-artboard="both-a"],
  [data-studio-root][data-mock-theme="light"] [data-artboard="both-a"] {
    --mock-bg: #ffffff;
    --mock-ink: #111111;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
  [data-studio-root][data-mock-theme="dark"] [data-artboard="both-a"] {
    --mock-bg: #111111;
    --mock-ink: #f5f5f5;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
</style>
<section data-artboard="both-a" data-artboard-title="Both Mode" data-device="desktop" style="width: 1080px; min-height: 720px; padding: 24px;">
  <svg width="0" height="0" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h16v16H4z"></path></svg>
  <div data-device="mobile" style="width: 390px; padding: 16px;">
    <button type="button" style="width: 28px; height: 28px; font-size: 12px; background: var(--mock-ink); color: var(--mock-bg); border: 0;">Go</button>
  </div>
</section>"""
        )
        html = assemble_canvas_mod.assemble_canvas(template, [frag], title="Both Strip Test")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_file = tmp_path / "both.html"
            mock_file.write_text(html, encoding="utf-8")

            # Verify desktop card does NOT acquire phone bezel border-radius (36px) from nested [data-device="mobile"]
            page = self._browser.new_page(viewport={"width": 1440, "height": 900})
            try:
                page.goto(mock_file.as_uri(), wait_until="domcontentloaded")
                radius = page.locator(".artboard-card").first.evaluate("el => getComputedStyle(el).borderRadius")
                self.assertNotEqual(radius, "36px")
            finally:
                page.close()

            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(mock_file), "--out", str(out_dir), "--strict"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 1, f"Expected --strict exit 1: stdout={proc.stdout}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertFalse(audit["passed"])
            self.assertGreaterEqual(len(audit["tinyTargets"]), 1, f"Expected tinyTargets on mobile strip: {audit}")
            self.assertGreaterEqual(len(audit["emptySvgs"]), 1, f"Expected emptySvgs failure: {audit}")

    def test_render_mock_catches_css_isolation_bleed_duplicate_ids_and_shell_mismatch(self):
        template = CANVAS_SHELL.read_text(encoding="utf-8")
        bad_styles = """
  <style data-artboard-style="style-a">
    :root { --leaked-var: red; }
    .unprefixed-card { padding: 4px; }
    [data-artboard="style-b"] { color: green; }
    @keyframes spin { from { opacity: 0; } to { opacity: 1; } }
    [data-artboard="style-a"] { --mock-bg: #ffffff; --mock-ink: #111111; }
  </style>"""
        # Inject colliding DOM IDs, duplicate data-artboard, and shell mismatch without crashing Playwright
        html = template.replace("</head>", bad_styles + "\n</head>", 1)
        html = html.replace(
            'data-artboard-shell="overview"', 'data-artboard-shell="wrong-shell-id"', 1
        )
        html = html.replace(
            'data-artboard="library"',
            'data-artboard="overview" id="dup-node"',
            1,
        )
        html = html.replace(
            'data-artboard="overview"',
            'data-artboard="overview" id="dup-node"',
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_file = tmp_path / "isolation-bad.html"
            mock_file.write_text(html, encoding="utf-8")
            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(mock_file), "--out", str(out_dir), "--strict", "--skip-mobile"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 1, f"Expected --strict exit 1: stdout={proc.stdout}\nstderr={proc.stderr}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertFalse(audit["passed"])
            reasons = {v.get("reason") for v in audit["cssIsolationViolations"]}
            self.assertIn("unscoped-selector", reasons)
            self.assertIn("unprefixed-keyframes", reasons)
            self.assertGreaterEqual(len(audit["duplicateIds"]), 1)
            self.assertGreaterEqual(len(audit["duplicateArtboards"]), 1)
            self.assertGreaterEqual(len(audit["shellMismatches"]), 1)

    def test_render_mock_handles_modern_colors_opacity_and_native_focus_scale(self):
        template = CANVAS_SHELL.read_text(encoding="utf-8")
        # Wide 1440px artboard with oklch high-contrast text AND a faded opacity: 0.25 low-contrast paragraph
        frag = assemble_canvas_mod.parse_fragment(
            """<style data-artboard-style="wide-a">
  [data-artboard="wide-a"],
  [data-studio-root][data-mock-theme="light"] [data-artboard="wide-a"] {
    --mock-bg: oklch(0.98 0.01 90);
    --mock-ink: oklch(0.2 0.02 250);
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
  [data-studio-root][data-mock-theme="dark"] [data-artboard="wide-a"] {
    --mock-bg: oklch(0.18 0.02 250);
    --mock-ink: oklch(0.95 0.01 90);
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
</style>
<section data-artboard="wide-a" data-artboard-title="Wide 1440" data-device="desktop" style="width: 1440px; min-height: 720px; padding: 32px;">
  <h1 style="font-size: 28px; margin: 0 0 12px;">Crisp OKLCH Headline</h1>
  <p style="font-size: 15px; opacity: 0.22; margin: 0;">Faded unreadable translucent copy</p>
</section>"""
        )
        html = assemble_canvas_mod.assemble_canvas(template, [frag], title="Modern Colors Test")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_file = tmp_path / "modern.html"
            mock_file.write_text(html, encoding="utf-8")
            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(mock_file), "--out", str(out_dir), "--strict", "--skip-mobile"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 1)
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertFalse(audit["passed"])
            # Measured at native 1:1 (1440px, not fit-shrunk to 1392px)
            self.assertEqual(audit["artboardAudits"][0]["width"], 1440)
            # High-contrast OKLCH headline passes; faded opacity copy is caught
            flagged_texts = [item["text"] for item in audit["lowContrast"]]
            self.assertTrue(any("Faded unreadable" in t for t in flagged_texts), f"Missed faded text: {audit['lowContrast']}")
            self.assertFalse(any("Crisp OKLCH" in t for t in flagged_texts), f"False positive on OKLCH: {audit['lowContrast']}")

    def test_scan_unauthorized_urls_ignores_plain_copy_and_catches_protocol_relative(self):
        sample = """<!DOCTYPE html>
<html>
<head>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">
  <style>
    @import "//cdn.example.com/reset.css";
    .bg { background: url("https://images.example.com/hero.jpg"); }
  </style>
</head>
<body>
  <p>Webhook endpoint: https://api.acme.dev/v1/hooks</p>
  <a href="https://docs.acme.dev/guide">Docs</a>
  <img src="//cdn.example.com/avatar.png" />
  <svg xmlns="http://www.w3.org/2000/svg"></svg>
</body>
</html>"""
        bad = render_mock_mod.scan_unauthorized_urls(sample)
        self.assertIn("https://fonts.googleapis.com/css2?family=Inter", bad)
        self.assertIn("//cdn.example.com/reset.css", bad)
        self.assertIn("https://images.example.com/hero.jpg", bad)
        self.assertIn("//cdn.example.com/avatar.png", bad)
        self.assertFalse(any("api.acme.dev" in u for u in bad))
        self.assertFalse(any("docs.acme.dev" in u for u in bad))
        self.assertFalse(any("tailwindcss.min.js" in u for u in bad))

    def test_canvas_shell_hardening_specificity_active_attr_aria_and_blur(self):
        shell = CANVAS_SHELL.read_text(encoding="utf-8")
        # Place scoped style BEFORE the shell's base <style> to prove :where(...) eliminates source-order fragility
        early_override = """<style data-artboard-style="library">
  [data-studio-root][data-mock-theme="dark"] [data-artboard="library"] {
    --mock-bg: #102030;
    background: var(--mock-bg);
  }
</style>
"""
        modified = shell.replace("<style>", early_override + "  <style>", 1)
        modified = modified.replace('data-active-artboard="overview"', 'data-active-artboard="library"', 1)

        with tempfile.TemporaryDirectory() as tmp:
            html_file = Path(tmp) / "hardened.html"
            html_file.write_text(modified, encoding="utf-8")

            page = self._browser.new_page(viewport={"width": 1440, "height": 900})
            try:
                page.goto(html_file.as_uri(), wait_until="domcontentloaded")
                page.wait_for_selector("[data-studio-root]")
                page.wait_for_timeout(100)

                # Honors data-active-artboard="library" on init
                self.assertEqual(
                    page.get_attribute("[data-studio-root]", "data-active-artboard"), "library"
                )

                # Scoped dark override wins even when declared BEFORE canvas-shell base <style>
                page.evaluate("() => window.MockStudio.setTheme('dark')")
                lib_bg = page.locator('[data-artboard="library"]').evaluate(
                    "el => getComputedStyle(el).backgroundColor"
                )
                self.assertEqual(lib_bg, "rgb(16, 32, 48)")

                # ARIA: .artboard-card drops role="button" and tabindex in Focus mode, restores in Canvas mode
                page.evaluate("() => window.MockStudio.focus('library')")
                card = page.locator('[data-artboard-shell="library"] .artboard-card')
                self.assertIsNone(card.get_attribute("role"))
                self.assertIsNone(card.get_attribute("tabindex"))
                page.evaluate("() => window.MockStudio.showCanvas()")
                self.assertEqual(card.get_attribute("role"), "button")
                self.assertEqual(card.get_attribute("tabindex"), "0")

                # Window blur clears stuck pointer pan state
                page.evaluate(
                    """() => {
                    const stage = document.querySelector('[data-canvas-stage]');
                    stage.dispatchEvent(new PointerEvent('pointerdown', {
                      bubbles: true, pointerId: 9, pointerType: 'mouse', button: 0, clientX: 50, clientY: 50
                    }));
                    window.dispatchEvent(new Event('blur'));
                  }"""
                )
                self.assertFalse(
                    page.locator("[data-canvas-stage]").evaluate("el => el.classList.contains('is-panning')")
                )
            finally:
                page.close()

            # Mobile .canvas-world.has-rows uses uniform 48px gap
            mpage = self._browser.new_page(
                viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
            )
            try:
                mpage.goto(html_file.as_uri(), wait_until="domcontentloaded")
                mpage.evaluate("() => document.querySelector('[data-canvas-world]').classList.add('has-rows')")
                gap = mpage.locator("[data-canvas-world]").evaluate("el => getComputedStyle(el).rowGap")
                self.assertEqual(gap, "48px")
            finally:
                mpage.close()

    def test_render_mock_ignores_svgs_inside_hidden_state_views(self):
        template = CANVAS_SHELL.read_text(encoding="utf-8")
        frag = assemble_canvas_mod.parse_fragment(
            """<style data-artboard-style="stateful-svg">
  [data-artboard="stateful-svg"],
  [data-studio-root][data-mock-theme="light"] [data-artboard="stateful-svg"] {
    --mock-bg: #ffffff;
    --mock-ink: #111111;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
  [data-studio-root][data-mock-theme="dark"] [data-artboard="stateful-svg"] {
    --mock-bg: #111111;
    --mock-ink: #f5f5f5;
    background: var(--mock-bg);
    color: var(--mock-ink);
  }
</style>
<section data-artboard="stateful-svg" data-artboard-title="Stateful SVG" data-device="desktop" style="width: 1080px; min-height: 720px; padding: 32px;">
  <div data-state-view="populated">
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle></svg>
    <p style="font-size: 16px;">Populated view with icon</p>
  </div>
  <div data-state-view="loading">
    <p style="font-size: 16px;">Loading records...</p>
  </div>
  <div data-state-view="empty">
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"></rect></svg>
    <p style="font-size: 16px;">No records yet</p>
  </div>
  <div data-state-view="error">
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 8v4m0 4h.01"></path></svg>
    <p style="font-size: 16px;">Could not load records</p>
  </div>
</section>"""
        )
        html = assemble_canvas_mod.assemble_canvas(template, [frag], title="Stateful SVG Test")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_file = tmp_path / "stateful-svg.html"
            mock_file.write_text(html, encoding="utf-8")
            out_dir = tmp_path / "out"
            proc = subprocess.run(
                [sys.executable, str(RENDER_SCRIPT), str(mock_file), "--out", str(out_dir), "--strict", "--skip-mobile"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            audit = json.loads((out_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertTrue(audit["passed"], f"Hidden state-view SVG falsely failed: {audit}")
            self.assertEqual(audit["emptySvgs"], [])


if __name__ == "__main__":
    unittest.main()
