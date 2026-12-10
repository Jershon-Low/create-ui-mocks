#!/usr/bin/env python3
"""Render a self-contained HTML UI mock artifact to PNG screenshots and run a comprehensive DOM/WCAG/CSP/nav/mobile audit."""

import argparse
import json
import re
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print(
        "Error: Playwright for Python is not installed.\n"
        "Install it with: pip install playwright && playwright install chromium\n"
        "Or render the HTML mock via your runtime's browser tool / headless Chrome.",
        file=sys.stderr,
    )
    raise SystemExit(2)

ALLOWED_EXTERNAL_PREFIXES = (
    "https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js",
    "http://www.w3.org/2000/svg",
    "https://www.w3.org/2000/svg",
)


def scan_unauthorized_urls(html_text: str) -> list[str]:
    urls = re.findall(r"""https?://[^\s"'<>)]+""", html_text)
    disallowed = []
    for url in urls:
        cleaned = url.rstrip(";,.")
        if not any(cleaned.startswith(ok) for ok in ALLOWED_EXTERNAL_PREFIXES):
            if cleaned not in disallowed:
                disallowed.append(cleaned)
    return disallowed


DOM_AUDIT_JS = """([artboardId, themeName]) => {
  const board = document.querySelector(`[data-artboard="${artboardId}"]`);
  if (!board) return { error: `Artboard ${artboardId} not found` };

  const parseColor = (str) => {
    if (!str || str === 'transparent') return [0, 0, 0, 0];
    const m = str.match(/rgba?\\((\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?)(?:,\\s*(\\d+(?:\\.\\d+)?))?\\)/);
    if (!m) return [0, 0, 0, 0];
    return [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), m[4] === undefined ? 1 : parseFloat(m[4])];
  };

  const compositeOver = (top, bottom) => {
    const a = top[3];
    if (a >= 0.999) return [top[0], top[1], top[2], 1];
    if (a <= 0.001) return bottom;
    const outA = a + bottom[3] * (1 - a);
    if (outA <= 0) return [0, 0, 0, 0];
    return [
      (top[0] * a + bottom[0] * bottom[3] * (1 - a)) / outA,
      (top[1] * a + bottom[1] * bottom[3] * (1 - a)) / outA,
      (top[2] * a + bottom[2] * bottom[3] * (1 - a)) / outA,
      outA,
    ];
  };

  const relLuminance = ([r, g, b]) => {
    const lin = (c) => {
      const s = c / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  };

  const contrastRatio = (c1, c2) => {
    const l1 = relLuminance(c1);
    const l2 = relLuminance(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };

  const resolveEffectiveBg = (el) => {
    const layers = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const bg = parseColor(getComputedStyle(cur).backgroundColor);
      if (bg[3] > 0.001) {
        layers.push(bg);
        if (bg[3] >= 0.999) break;
      }
      cur = cur.parentElement;
    }
    const rootScheme = getComputedStyle(document.documentElement).colorScheme || '';
    const isRootDark = rootScheme.trim() === 'dark' || rootScheme.trim() === 'only dark';
    let base = isRootDark ? [18, 18, 18, 1] : [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) {
      base = compositeOver(layers[i], base);
    }
    return base;
  };

  const boardRect = board.getBoundingClientRect();
  const isMobile = board.getAttribute('data-device') === 'mobile' || boardRect.width <= 480;
  const overflowX = board.scrollWidth > board.clientWidth + 2;

  const tinyText = [];
  const tinyTargets = [];
  const brokenImages = [];
  const emptySvgs = [];
  const lowContrast = [];
  const overlaps = [];

  for (const img of board.querySelectorAll('img')) {
    if (!img.complete || img.naturalWidth === 0) {
      brokenImages.push(img.getAttribute('src') || '<missing src>');
    }
  }

  for (const svg of board.querySelectorAll('svg')) {
    const r = svg.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) {
      emptySvgs.push(svg.outerHTML.slice(0, 80));
    }
  }

  const interactiveBoxes = [];

  for (const el of board.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.05) continue;

    // Direct visible text node checks: < 12px floor & WCAG 2.1 contrast
    let directText = '';
    for (const node of el.childNodes) {
      if (node.nodeType === 3 && node.textContent.trim()) {
        directText = node.textContent.trim();
        break;
      }
    }

    if (directText) {
      const size = parseFloat(cs.fontSize);
      const weight = parseInt(cs.fontWeight, 10) || 400;
      if (size < 12) {
        tinyText.push({
          artboard: artboardId,
          text: directText.slice(0, 40),
          fontSize: cs.fontSize,
        });
      }

      if (!el.matches(':disabled, [aria-disabled="true"]')) {
        const fgRaw = parseColor(cs.color);
        const bgEff = resolveEffectiveBg(el);
        const fgEff = compositeOver(fgRaw, bgEff);
        const ratio = contrastRatio(fgEff, bgEff);
        const isLarge = size >= 24 || (size >= 18.66 && weight >= 700);
        const required = isLarge ? 3.0 : 4.5;
        if (ratio < required - 0.05) {
          lowContrast.push({
            artboard: artboardId,
            theme: themeName,
            text: directText.slice(0, 40),
            ratio: Number(ratio.toFixed(2)),
            required,
            fg: cs.color,
            bg: `rgb(${Math.round(bgEff[0])}, ${Math.round(bgEff[1])}, ${Math.round(bgEff[2])})`,
          });
        }
      }
    }

    if (el.matches('a, button, input, select, textarea, [role="button"]')) {
      if (isMobile && cs.display !== 'inline') {
        if (r.width < 44 || r.height < 44) {
          tinyTargets.push({
            artboard: artboardId,
            tag: el.tagName,
            text: el.textContent.trim().slice(0, 30),
            w: Math.round(r.width),
            h: Math.round(r.height),
          });
        }
      }
      if (!el.hasAttribute('data-allow-overlap') && !el.closest('[data-allow-overlap]')) {
        interactiveBoxes.push({
          el,
          label: el.textContent.trim().slice(0, 28) || el.getAttribute('aria-label') || el.tagName,
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
        });
      }
    }
  }

  // Check pairwise overlaps among non-nested interactive controls
  for (let i = 0; i < interactiveBoxes.length; i++) {
    for (let j = i + 1; j < interactiveBoxes.length; j++) {
      const a = interactiveBoxes[i];
      const b = interactiveBoxes[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 2 && oy > 2) {
        overlaps.push({
          artboard: artboardId,
          theme: themeName,
          a: a.label,
          b: b.label,
          overlapPx: [Math.round(ox), Math.round(oy)],
        });
      }
    }
  }

  return {
    artboard: artboardId,
    width: Math.round(boardRect.width),
    height: Math.round(boardRect.height),
    scrollWidth: board.scrollWidth,
    clientWidth: board.clientWidth,
    overflowX,
    tinyText: tinyText.slice(0, 15),
    tinyTargets: tinyTargets.slice(0, 15),
    lowContrast: lowContrast.slice(0, 20),
    overlaps: overlaps.slice(0, 15),
    brokenImages,
    emptySvgs: emptySvgs.slice(0, 10),
  };
}"""

MOBILE_TOOLBAR_AUDIT_JS = """() => {
  const bar = document.querySelector('.studio-toolbar');
  if (!bar) return { ok: true, skipped: true, issues: [] };
  const vw = window.innerWidth;
  const issues = [];
  if (bar.scrollWidth > bar.clientWidth + 1) {
    issues.push(`toolbar horizontal overflow (${bar.scrollWidth}px > ${bar.clientWidth}px)`);
  }
  const controls = Array.from(
    document.querySelectorAll('.studio-toolbar button, .studio-toolbar select, .studio-zoom-group button')
  ).filter((el) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  }).map((el) => {
    const r = el.getBoundingClientRect();
    return {
      action: el.getAttribute('data-action') || el.textContent.trim(),
      left: r.left, right: r.right, top: r.top, bottom: r.bottom,
    };
  });

  for (const c of controls) {
    if (c.left < -1 || c.right > vw + 1) {
      issues.push(`control "${c.action}" clipped outside ${vw}px viewport`);
    }
  }
  for (let i = 0; i < controls.length; i++) {
    for (let j = i + 1; j < controls.length; j++) {
      const a = controls[i], b = controls[j];
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 1 && oy > 1) {
        issues.push(`controls "${a.action}" and "${b.action}" overlap`);
      }
    }
  }
  return { ok: issues.length === 0, skipped: false, issues };
}"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render a UI mock HTML artifact and audit layout, CSP, WCAG contrast, overlaps, nav links, states, and mobile controls."
    )
    parser.add_argument("html_file", help="Path to the self-contained HTML mock artifact")
    parser.add_argument("--out", required=True, help="Directory to save PNG screenshots and audit.json")
    parser.add_argument("--viewport", default="1440x900", help="Desktop viewport WxH (default: 1440x900)")
    parser.add_argument("--themes", default="light,dark", help="Comma-separated mock themes to capture")
    parser.add_argument("--states", default="populated", help="Comma-separated primary mock states to capture across all artboards")
    parser.add_argument(
        "--skip-extra-states",
        action="store_true",
        help="Skip automatic loading/empty/error state captures on the first artboard",
    )
    parser.add_argument(
        "--skip-mobile",
        action="store_true",
        help="Skip automatic 375x812 mobile overview capture and mobile toolbar audit",
    )
    parser.add_argument(
        "--allow-external",
        action="store_true",
        help="Skip strict artifact CSP blocking of external URLs (for non-sandboxed local previews)",
    )
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if audit fails")
    args = parser.parse_args()

    html_path = Path(args.html_file).resolve()
    if not html_path.exists():
        print(f"Error: HTML file not found: {html_path}", file=sys.stderr)
        return 2

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    vw, vh = (int(x) for x in args.viewport.lower().split("x"))
    themes = [t.strip() for t in args.themes.split(",") if t.strip()]
    states = [s.strip() for s in args.states.split(",") if s.strip()]

    html_text = html_path.read_text(encoding="utf-8")
    unauthorized_urls = [] if args.allow_external else scan_unauthorized_urls(html_text)

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    screenshots: list[str] = []
    artboard_audits: list[dict] = []
    all_tiny_text: list[dict] = []
    all_tiny_targets: list[dict] = []
    all_low_contrast: list[dict] = []
    all_overlaps: list[dict] = []
    all_broken_images: list[str] = []
    overflow_artboards: list[str] = []
    broken_nav_targets: list[dict] = []
    verified_nav_transitions = 0
    mobile_toolbar_ok = True
    mobile_toolbar_issues: list[str] = []

    def install_csp_route(page):
        if args.allow_external:
            return

        def handle_route(route):
            url = route.request.url
            if url.startswith(("file://", "data:", "blob:")):
                route.continue_()
            elif any(url.startswith(ok) for ok in ALLOWED_EXTERNAL_PREFIXES):
                route.continue_()
            else:
                route.abort("blockedbyclient")

        page.route("**/*", handle_route)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": vw, "height": vh})
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "requestfailed",
            lambda req: failed_requests.append(f"{req.url} ({req.failure})"),
        )

        install_csp_route(page)
        page.goto(html_path.as_uri(), wait_until="networkidle")
        page.wait_for_timeout(250)

        has_studio = page.evaluate("() => Boolean(window.MockStudio)")
        if has_studio:
            page.evaluate("() => { window.MockStudio.showCanvas(); window.MockStudio.fit(); }")
            page.wait_for_timeout(200)

        overview_path = out_dir / "canvas-overview.png"
        page.screenshot(path=str(overview_path))
        screenshots.append(str(overview_path))

        artboard_ids = page.evaluate(
            "() => Array.from(document.querySelectorAll('[data-artboard]')).map(el => el.getAttribute('data-artboard'))"
        )
        artboard_id_set = set(artboard_ids)

        active_themes = themes if has_studio else themes[:1]

        # Primary captures & DOM/WCAG/overlap audits across artboards and themes
        for state_name in states:
            for theme_name in active_themes:
                if has_studio:
                    page.evaluate(
                        "([s, t]) => { window.MockStudio.setState(s); window.MockStudio.setTheme(t); }",
                        [state_name, theme_name],
                    )
                for aid in artboard_ids:
                    if has_studio:
                        page.evaluate("(id) => window.MockStudio.focus(id)", aid)
                        page.wait_for_timeout(120)

                    board_loc = page.locator(f'[data-artboard="{aid}"]')
                    suffix = f"-{state_name}" if state_name != "populated" else ""
                    shot_path = out_dir / f"focus-{aid}-{theme_name}{suffix}.png"
                    board_loc.screenshot(path=str(shot_path))
                    screenshots.append(str(shot_path))

                    audit_res = page.evaluate(DOM_AUDIT_JS, [aid, theme_name])
                    audit_res["theme"] = theme_name
                    audit_res["state"] = state_name
                    artboard_audits.append(audit_res)

                    if audit_res.get("overflowX") and aid not in overflow_artboards:
                        overflow_artboards.append(aid)
                    for item in audit_res.get("tinyText", []):
                        if item not in all_tiny_text:
                            all_tiny_text.append(item)
                    for item in audit_res.get("tinyTargets", []):
                        if item not in all_tiny_targets:
                            all_tiny_targets.append(item)
                    for item in audit_res.get("lowContrast", []):
                        if item not in all_low_contrast:
                            all_low_contrast.append(item)
                    for item in audit_res.get("overlaps", []):
                        if item not in all_overlaps:
                            all_overlaps.append(item)
                    for img in audit_res.get("brokenImages", []):
                        if img not in all_broken_images:
                            all_broken_images.append(img)

        # Extra UI states capture on first artboard (loading / empty / error) when [data-state-view] exists
        has_state_views = page.evaluate("() => Boolean(document.querySelector('[data-state-view]'))")
        if has_studio and has_state_views and not args.skip_extra_states and artboard_ids:
            first_id = artboard_ids[0]
            base_theme = themes[0] if themes else "light"
            for extra_state in ("loading", "empty", "error"):
                if extra_state in states:
                    continue
                page.evaluate(
                    "([id, s, t]) => { window.MockStudio.setState(s); window.MockStudio.setTheme(t); window.MockStudio.focus(id); }",
                    [first_id, extra_state, base_theme],
                )
                page.wait_for_timeout(100)
                extra_shot = out_dir / f"focus-{first_id}-{base_theme}-{extra_state}.png"
                page.locator(f'[data-artboard="{first_id}"]').screenshot(path=str(extra_shot))
                screenshots.append(str(extra_shot))

        # Programmatic [data-nav-target] verification (static + live Focus-mode click check)
        if has_studio:
            page.evaluate(
                "() => { window.MockStudio.setState('populated'); window.MockStudio.setTheme('light'); }"
            )
        nav_entries = page.evaluate(
            """() => {
            const out = [];
            for (const board of document.querySelectorAll('[data-artboard]')) {
              const from = board.getAttribute('data-artboard');
              board.querySelectorAll('[data-nav-target]').forEach((el, idx) => {
                out.push({
                  from,
                  target: el.getAttribute('data-nav-target') || '',
                  label: el.textContent.trim().slice(0, 32) || el.getAttribute('aria-label') || el.tagName,
                  idx,
                });
              });
            }
            return out;
          }"""
        )

        tested_pairs: set[tuple[str, str]] = set()
        for entry in nav_entries:
            src = entry["from"]
            tgt = entry["target"]
            if not tgt or tgt not in artboard_id_set:
                broken_nav_targets.append(
                    {"from": src, "target": tgt, "label": entry["label"], "reason": "target-not-found"}
                )
                continue
            if has_studio and src != tgt and (src, tgt) not in tested_pairs:
                tested_pairs.add((src, tgt))
                page.evaluate("(id) => window.MockStudio.focus(id)", src)
                page.wait_for_timeout(60)
                btn = page.locator(f'[data-artboard="{src}"] [data-nav-target="{tgt}"]').first
                if btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(60)
                    active_now = page.get_attribute("[data-studio-root]", "data-active-artboard")
                    if active_now == tgt:
                        verified_nav_transitions += 1
                    else:
                        broken_nav_targets.append(
                            {
                                "from": src,
                                "target": tgt,
                                "label": entry["label"],
                                "reason": f"click-stayed-on-{active_now}",
                            }
                        )

        # Mobile 375x812 overview capture & studio toolbar check
        if not args.skip_mobile:
            mpage = browser.new_page(
                viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
            )
            install_csp_route(mpage)
            mpage.goto(html_path.as_uri(), wait_until="networkidle")
            mpage.wait_for_timeout(200)
            if mpage.evaluate("() => Boolean(window.MockStudio)"):
                mpage.evaluate("() => { window.MockStudio.showCanvas(); window.MockStudio.fit(); }")
                mpage.wait_for_timeout(180)
            mobile_shot = out_dir / "canvas-overview-mobile.png"
            mpage.screenshot(path=str(mobile_shot))
            screenshots.append(str(mobile_shot))

            mob_audit = mpage.evaluate(MOBILE_TOOLBAR_AUDIT_JS)
            mobile_toolbar_ok = bool(mob_audit.get("ok", True))
            mobile_toolbar_issues = list(mob_audit.get("issues", []))
            mpage.close()

        browser.close()

    passed = (
        len(unauthorized_urls) == 0
        and len(console_errors) == 0
        and len(page_errors) == 0
        and len(overflow_artboards) == 0
        and len(all_tiny_text) == 0
        and len(all_low_contrast) == 0
        and len(all_overlaps) == 0
        and len(all_broken_images) == 0
        and len(broken_nav_targets) == 0
        and mobile_toolbar_ok
        and len(artboard_ids) > 0
    )

    report = {
        "htmlFile": str(html_path),
        "artboardCount": len(artboard_ids),
        "artboards": artboard_ids,
        "screenshots": screenshots,
        "unauthorizedExternalUrls": unauthorized_urls,
        "consoleErrors": console_errors,
        "pageErrors": page_errors,
        "failedRequests": failed_requests,
        "overflowArtboards": overflow_artboards,
        "tinyText": all_tiny_text,
        "tinyTargets": all_tiny_targets,
        "lowContrast": all_low_contrast,
        "overlaps": all_overlaps,
        "brokenImages": all_broken_images,
        "brokenNavTargets": broken_nav_targets,
        "verifiedNavTransitions": verified_nav_transitions,
        "mobileToolbarOk": mobile_toolbar_ok,
        "mobileToolbarIssues": mobile_toolbar_issues,
        "artboardAudits": artboard_audits,
        "passed": passed,
    }

    audit_path = out_dir / "audit.json"
    audit_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Render complete: {len(screenshots)} screenshots saved to {out_dir}")
    print(f"Artboards ({len(artboard_ids)}): {', '.join(artboard_ids)}")
    print(f"Verified nav transitions: {verified_nav_transitions} | Mobile toolbar OK: {mobile_toolbar_ok}")
    print(f"Audit passed: {passed}")
    if not passed:
        if unauthorized_urls:
            print(f"  - Disallowed external URLs: {unauthorized_urls}")
        if console_errors:
            print(f"  - Console errors: {console_errors}")
        if page_errors:
            print(f"  - Page errors: {page_errors}")
        if overflow_artboards:
            print(f"  - Overflowing artboards: {overflow_artboards}")
        if all_tiny_text:
            print(f"  - Tiny text (<12px): {all_tiny_text[:5]}")
        if all_low_contrast:
            print(f"  - Low WCAG contrast: {all_low_contrast[:5]}")
        if all_overlaps:
            print(f"  - Overlapping controls: {all_overlaps[:5]}")
        if all_broken_images:
            print(f"  - Broken images: {all_broken_images}")
        if broken_nav_targets:
            print(f"  - Broken nav targets: {broken_nav_targets[:5]}")
        if not mobile_toolbar_ok:
            print(f"  - Mobile toolbar issues: {mobile_toolbar_issues}")
    print("Screenshots:")
    for s in screenshots:
        print(f"  {s}")

    if args.strict and not passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
