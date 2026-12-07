#!/usr/bin/env python3
"""Render a self-contained HTML UI mock artifact to PNG screenshots and run a quantitative DOM audit."""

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


DOM_AUDIT_JS = """(artboardId) => {
  const board = document.querySelector(`[data-artboard="${artboardId}"]`);
  if (!board) return { error: `Artboard ${artboardId} not found` };

  const boardRect = board.getBoundingClientRect();
  const isMobile = board.getAttribute('data-device') === 'mobile' || boardRect.width <= 480;
  const overflowX = board.scrollWidth > board.clientWidth + 2;

  const tinyText = [];
  const tinyTargets = [];
  const brokenImages = [];
  const emptySvgs = [];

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

  for (const el of board.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;

    // Check direct visible text nodes for < 12px floor
    for (const node of el.childNodes) {
      if (node.nodeType === 3 && node.textContent.trim()) {
        const size = parseFloat(cs.fontSize);
        if (size < 12) {
          tinyText.push({
            artboard: artboardId,
            text: node.textContent.trim().slice(0, 40),
            fontSize: cs.fontSize,
          });
        }
        break;
      }
    }

    if (isMobile && el.matches('a, button, input, select, textarea, [role="button"]') && cs.display !== 'inline') {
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
    brokenImages,
    emptySvgs: emptySvgs.slice(0, 10),
  };
}"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render a UI mock HTML artifact and audit layout, CSP, and typography."
    )
    parser.add_argument("html_file", help="Path to the self-contained HTML mock artifact")
    parser.add_argument("--out", required=True, help="Directory to save PNG screenshots and audit.json")
    parser.add_argument("--viewport", default="1440x900", help="Viewport WxH (default: 1440x900)")
    parser.add_argument("--themes", default="light,dark", help="Comma-separated mock themes to capture")
    parser.add_argument("--states", default="populated", help="Comma-separated mock states to capture")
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
    all_broken_images: list[str] = []
    overflow_artboards: list[str] = []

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

        # Enforce artifact CSP by default; when --allow-external is set, allow normal requests
        if not args.allow_external:
            def handle_route(route):
                url = route.request.url
                if url.startswith(("file://", "data:", "blob:")):
                    route.continue_()
                elif any(url.startswith(ok) for ok in ALLOWED_EXTERNAL_PREFIXES):
                    route.continue_()
                else:
                    route.abort("blockedbyclient")

            page.route("**/*", handle_route)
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

        for state_name in states:
            for theme_name in themes:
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

                    # Audit in primary state & first theme (plus check overflow in all)
                    audit_res = page.evaluate(DOM_AUDIT_JS, aid)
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
                    for img in audit_res.get("brokenImages", []):
                        if img not in all_broken_images:
                            all_broken_images.append(img)

        browser.close()

    passed = (
        len(unauthorized_urls) == 0
        and len(console_errors) == 0
        and len(page_errors) == 0
        and len(overflow_artboards) == 0
        and len(all_tiny_text) == 0
        and len(all_broken_images) == 0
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
        "brokenImages": all_broken_images,
        "artboardAudits": artboard_audits,
        "passed": passed,
    }

    audit_path = out_dir / "audit.json"
    audit_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Render complete: {len(screenshots)} screenshots saved to {out_dir}")
    print(f"Artboards ({len(artboard_ids)}): {', '.join(artboard_ids)}")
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
        if all_broken_images:
            print(f"  - Broken images: {all_broken_images}")
    print("Screenshots:")
    for s in screenshots:
        print(f"  {s}")

    if args.strict and not passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
