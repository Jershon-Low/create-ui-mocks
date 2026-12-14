#!/usr/bin/env python3
"""Render a self-contained HTML UI mock artifact to PNG screenshots and run a comprehensive DOM/WCAG/CSP/isolation/nav/mobile audit."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import re
import sys
from pathlib import Path
from typing import Optional

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError:
    print(
        "Error: Playwright for Python is not installed.\n"
        "Install it with: pip install playwright && playwright install chromium\n"
        "Or render the HTML mock via your runtime's browser tool / headless Chrome.",
        file=sys.stderr,
    )
    raise SystemExit(2)

ALLOWED_EXTERNAL_URLS = (
    "https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js",
    "http://www.w3.org/2000/svg",
    "https://www.w3.org/2000/svg",
)
# Kept as alias for backwards compatibility with existing imports/tests
ALLOWED_EXTERNAL_PREFIXES = ALLOWED_EXTERNAL_URLS

_CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\(\s*)?['"]([^'"]+)['"]\s*\)?""", re.IGNORECASE
)
_RESOURCE_HREF_TAGS = frozenset({"link", "image", "use", "feimage", "script"})


def is_allowed_external_url(url: str) -> bool:
    cleaned = url.strip().rstrip(";,.")
    if cleaned in ALLOWED_EXTERNAL_URLS:
        return True
    # Allow query/hash variants only on the exact allowlisted script path
    for ok in ALLOWED_EXTERNAL_URLS:
        if cleaned.startswith(ok + "?") or cleaned.startswith(ok + "#"):
            return True
    return False


def _is_external_ref(raw_url: str) -> bool:
    u = raw_url.strip()
    if not u:
        return False
    low = u.lower()
    if low.startswith(("data:", "blob:", "file:", "about:", "javascript:", "#")):
        return False
    return low.startswith(("http://", "https://", "//"))


def _extract_css_external_urls(css_text: str) -> list[str]:
    found: list[str] = []
    # Strip CSS block comments before scanning
    cleaned_css = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    for match in _CSS_URL_RE.finditer(cleaned_css):
        ref = match.group(2).strip()
        if _is_external_ref(ref):
            found.append(ref)
    for match in _CSS_IMPORT_RE.finditer(cleaned_css):
        ref = match.group(1).strip()
        if _is_external_ref(ref):
            found.append(ref)
    return found


class _ResourceUrlScanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.urls: list[str] = []
        self._in_style = False
        self._style_chunks: list[str] = []

    def _record(self, raw_url: str) -> None:
        cleaned = raw_url.strip().rstrip(";,.")
        if _is_external_ref(cleaned) and cleaned not in self.urls:
            self.urls.append(cleaned)

    def _inspect_attrs(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        for k, v in attrs:
            if not v:
                continue
            attr = k.lower()
            if attr in ("src", "poster") or (attr == "data" and t == "object"):
                self._record(v)
            elif attr == "srcset":
                for item in v.split(","):
                    parts = item.strip().split()
                    if parts:
                        self._record(parts[0])
            elif attr in ("href", "xlink:href") and t in _RESOURCE_HREF_TAGS:
                self._record(v)
            elif attr == "style":
                for ref in _extract_css_external_urls(v):
                    self._record(ref)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        self._inspect_attrs(tag, attrs)
        if tag.lower() == "style":
            self._in_style = True
            self._style_chunks = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        self._inspect_attrs(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style" and self._in_style:
            self._in_style = False
            for ref in _extract_css_external_urls("".join(self._style_chunks)):
                self._record(ref)
            self._style_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._style_chunks.append(data)


def scan_unauthorized_urls(html_text: str) -> list[str]:
    """Scan resource-loading HTML attributes and CSS url()/@import for disallowed external URLs."""
    scanner = _ResourceUrlScanner()
    scanner.feed(html_text)
    scanner.close()
    return [u for u in scanner.urls if not is_allowed_external_url(u)]


ISOLATION_AUDIT_JS = """(hasStudio) => {
  const duplicateArtboards = [];
  const artboardCounts = new Map();
  for (const el of document.querySelectorAll('[data-artboard]')) {
    const id = el.getAttribute('data-artboard') || '';
    artboardCounts.set(id, (artboardCounts.get(id) || 0) + 1);
  }
  for (const [id, count] of artboardCounts.entries()) {
    if (count > 1) duplicateArtboards.push({ id, count });
  }

  const duplicateIds = [];
  const idCounts = new Map();
  for (const el of document.querySelectorAll('[id]')) {
    const id = (el.getAttribute('id') || '').trim();
    if (!id) continue;
    idCounts.set(id, (idCounts.get(id) || 0) + 1);
  }
  for (const [id, count] of idCounts.entries()) {
    if (count > 1) duplicateIds.push({ id, count });
  }

  const shellMismatches = [];
  if (hasStudio) {
    for (const shell of document.querySelectorAll('[data-artboard-shell]')) {
      const shellId = shell.getAttribute('data-artboard-shell') || '';
      const boards = Array.from(shell.querySelectorAll('[data-artboard]'));
      if (boards.length !== 1) {
        shellMismatches.push({
          shellId,
          reason: `expected 1 inner [data-artboard], found ${boards.length}`,
        });
      } else {
        const boardId = boards[0].getAttribute('data-artboard') || '';
        if (shellId !== boardId) {
          shellMismatches.push({
            shellId,
            boardId,
            reason: 'shell-board-id-mismatch',
          });
        }
      }
    }
    for (const board of document.querySelectorAll('[data-artboard]')) {
      const boardId = board.getAttribute('data-artboard') || '';
      const shell = board.closest('[data-artboard-shell]');
      if (!shell) {
        shellMismatches.push({
          boardId,
          reason: 'artboard-missing-shell-wrapper',
        });
      }
    }
  }

  // Split CSS selector lists at top-level commas (respecting (...) and [...] nesting)
  const splitSelectorList = (selectorText) => {
    const parts = [];
    let cur = '';
    let paren = 0;
    let bracket = 0;
    let quote = null;
    for (let i = 0; i < selectorText.length; i++) {
      const ch = selectorText[i];
      if (quote) {
        cur += ch;
        if (ch === quote && selectorText[i - 1] !== '\\\\') quote = null;
        continue;
      }
      if (ch === '"' || ch === "'") {
        quote = ch;
        cur += ch;
      } else if (ch === '(') {
        paren++;
        cur += ch;
      } else if (ch === ')') {
        paren = Math.max(0, paren - 1);
        cur += ch;
      } else if (ch === '[') {
        bracket++;
        cur += ch;
      } else if (ch === ']') {
        bracket = Math.max(0, bracket - 1);
        cur += ch;
      } else if (ch === ',' && paren === 0 && bracket === 0) {
        if (cur.trim()) parts.push(cur.trim());
        cur = '';
      } else {
        cur += ch;
      }
    }
    if (cur.trim()) parts.push(cur.trim());
    return parts;
  };

  const escapeRegex = (s) => s.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');

  const cssIsolationViolations = [];
  for (const styleEl of document.querySelectorAll('style[data-artboard-style]')) {
    const scopeId = (styleEl.getAttribute('data-artboard-style') || '').trim();
    if (!scopeId) {
      cssIsolationViolations.push({ scope: '', reason: 'empty-data-artboard-style' });
      continue;
    }
    const sheet = styleEl.sheet;
    if (!sheet) {
      cssIsolationViolations.push({ scope: scopeId, reason: 'stylesheet-not-parsed' });
      continue;
    }

    const ownAttrRe = new RegExp(`\\\\[data-artboard\\\\s*=\\\\s*["']?${escapeRegex(scopeId)}["']?\\\\s*\\\\]`);
    const anyArtboardRe = /\\[data-artboard(?:\\s*=\\s*["']?([^"'\\]\\s]+)["']?)?\\s*\\]/g;

    const visitRules = (rules) => {
      for (const rule of Array.from(rules || [])) {
        if (typeof CSSImportRule !== 'undefined' && rule instanceof CSSImportRule) {
          cssIsolationViolations.push({
            scope: scopeId,
            reason: 'forbidden-at-import',
            rule: rule.cssText.slice(0, 120),
          });
        } else if (typeof CSSKeyframesRule !== 'undefined' && rule instanceof CSSKeyframesRule) {
          if (!rule.name.startsWith(`${scopeId}-`)) {
            cssIsolationViolations.push({
              scope: scopeId,
              reason: 'unprefixed-keyframes',
              name: rule.name,
            });
          }
        } else if (typeof CSSStyleRule !== 'undefined' && rule instanceof CSSStyleRule) {
          const selectors = splitSelectorList(rule.selectorText);
          for (const sel of selectors) {
            if (!ownAttrRe.test(sel)) {
              cssIsolationViolations.push({
                scope: scopeId,
                reason: 'unscoped-selector',
                selector: sel.slice(0, 140),
              });
              continue;
            }
            if (/\\.studio-/.test(sel)) {
              cssIsolationViolations.push({
                scope: scopeId,
                reason: 'targets-studio-chrome',
                selector: sel.slice(0, 140),
              });
              continue;
            }
            anyArtboardRe.lastIndex = 0;
            let m;
            while ((m = anyArtboardRe.exec(sel)) !== null) {
              const target = m[1];
              if (!target || target !== scopeId) {
                cssIsolationViolations.push({
                  scope: scopeId,
                  reason: 'targets-other-or-bare-artboard',
                  selector: sel.slice(0, 140),
                });
                break;
              }
            }
          }
        } else if (rule.cssRules) {
          visitRules(rule.cssRules);
        }
      }
    };

    try {
      visitRules(sheet.cssRules);
    } catch (err) {
      cssIsolationViolations.push({
        scope: scopeId,
        reason: `cssom-read-error: ${String(err)}`,
      });
    }
  }

  return {
    duplicateArtboards,
    duplicateIds: duplicateIds.slice(0, 25),
    shellMismatches: shellMismatches.slice(0, 25),
    cssIsolationViolations: cssIsolationViolations.slice(0, 25),
  };
}"""


DOM_AUDIT_JS = """([artboardId, themeName]) => {
  const board = document.querySelector(`[data-artboard="${artboardId}"]`);
  if (!board) return { error: `Artboard ${artboardId} not found` };

  const colorCanvas = document.createElement('canvas');
  colorCanvas.width = 1;
  colorCanvas.height = 1;
  const colorCtx = colorCanvas.getContext('2d', { willReadFrequently: true });
  const colorCache = new Map();

  const parseColor = (str) => {
    if (!str || str === 'transparent') return [0, 0, 0, 0];
    if (colorCache.has(str)) return colorCache.get(str);
    let result = null;
    const m = str.match(
      /^rgba?\\(\\s*(\\d+(?:\\.\\d+)?)\\s*,\\s*(\\d+(?:\\.\\d+)?)\\s*,\\s*(\\d+(?:\\.\\d+)?)(?:\\s*,\\s*(\\d+(?:\\.\\d+)?))?\\s*\\)$/
    );
    if (m) {
      result = [
        parseFloat(m[1]),
        parseFloat(m[2]),
        parseFloat(m[3]),
        m[4] === undefined ? 1 : parseFloat(m[4]),
      ];
    } else if (colorCtx) {
      colorCtx.clearRect(0, 0, 1, 1);
      colorCtx.fillStyle = 'rgba(0, 0, 0, 0)';
      colorCtx.fillStyle = str;
      colorCtx.fillRect(0, 0, 1, 1);
      const data = colorCtx.getImageData(0, 0, 1, 1).data;
      result = [data[0], data[1], data[2], data[3] / 255];
    } else {
      result = [0, 0, 0, 0];
    }
    colorCache.set(str, result);
    return result;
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
      return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  };

  const contrastRatio = (c1, c2) => {
    const l1 = relLuminance(c1);
    const l2 = relLuminance(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };

  const getEffectiveOpacity = (el) => {
    let op = 1;
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const o = parseFloat(getComputedStyle(cur).opacity);
      if (!Number.isNaN(o)) op *= o;
      if (op < 0.05) return op;
      if (cur === board) break;
      cur = cur.parentElement;
    }
    return op;
  };

  const resolveColorsForText = (el, fgRaw) => {
    // Walk ancestor chain from root down to el, folding each layer's background & group opacity
    const chain = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      chain.push(cur);
      cur = cur.parentElement;
    }
    const rootScheme = getComputedStyle(document.documentElement).colorScheme || '';
    const isRootDark = rootScheme.trim() === 'dark' || rootScheme.trim() === 'only dark';
    let bg = isRootDark ? [18, 18, 18, 1] : [255, 255, 255, 1];

    // Collect opacity stack from el up to nearest ancestor (folding opacity on transparent wrappers)
    for (let i = chain.length - 1; i >= 0; i--) {
      const node = chain[i];
      const cs = getComputedStyle(node);
      const nodeBg = parseColor(cs.backgroundColor);
      const nodeOp = Number.isNaN(parseFloat(cs.opacity)) ? 1 : parseFloat(cs.opacity);
      if (nodeBg[3] > 0.001) {
        const effBgLayer = [nodeBg[0], nodeBg[1], nodeBg[2], nodeBg[3] * nodeOp];
        bg = compositeOver(effBgLayer, bg);
      }
    }

    // Effective opacity affecting the text glyph itself relative to its rendered backdrop
    let textGroupOp = 1;
    for (let i = 0; i < chain.length; i++) {
      const node = chain[i];
      const cs = getComputedStyle(node);
      const nodeOp = Number.isNaN(parseFloat(cs.opacity)) ? 1 : parseFloat(cs.opacity);
      textGroupOp *= nodeOp;
      const nodeBg = parseColor(cs.backgroundColor);
      if (nodeBg[3] >= 0.999 && nodeOp >= 0.999) break;
    }
    const fgAdjusted = [fgRaw[0], fgRaw[1], fgRaw[2], fgRaw[3] * textGroupOp];
    const fgEff = compositeOver(fgAdjusted, bg);
    return { fgEff, bgEff: bg };
  };

  const boardRect = board.getBoundingClientRect();
  const isMobileBoard = board.getAttribute('data-device') === 'mobile' || boardRect.width <= 480;
  const overflowX = board.scrollWidth > board.clientWidth + 2;

  const tinyText = [];
  const tinyTargets = [];
  const brokenImages = [];
  const emptySvgs = [];
  const lowContrast = [];
  const overlaps = [];

  for (const img of board.querySelectorAll('img')) {
    const cs = getComputedStyle(img);
    if (cs.display === 'none' || cs.visibility === 'hidden' || getEffectiveOpacity(img) < 0.05) continue;
    if (!img.complete || img.naturalWidth === 0) {
      brokenImages.push(img.getAttribute('src') || '<missing src>');
    }
  }

  for (const svg of board.querySelectorAll('svg')) {
    const cs = getComputedStyle(svg);
    if (cs.display === 'none' || cs.visibility === 'hidden' || getEffectiveOpacity(svg) < 0.05) continue;
    const r = svg.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) {
      let hiddenAncestor = false;
      let p = svg.parentElement;
      while (p && p !== board.parentElement) {
        if (getComputedStyle(p).display === 'none') {
          hiddenAncestor = true;
          break;
        }
        p = p.parentElement;
      }
      if (!hiddenAncestor) {
        emptySvgs.push(svg.outerHTML.slice(0, 80));
      }
    }
  }

  const interactiveBoxes = [];

  for (const el of board.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    if (getEffectiveOpacity(el) < 0.05) continue;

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
        const { fgEff, bgEff } = resolveColorsForText(el, fgRaw);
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
      const inMobileContext = isMobileBoard || Boolean(el.closest('[data-device="mobile"]'));
      if (inMobileContext && cs.display !== 'inline') {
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

MOBILE_POPOVER_AUDIT_JS = """() => {
  const panel = document.querySelector('[data-options-panel]');
  if (!panel) return [];
  const cs = getComputedStyle(panel);
  if (cs.display === 'none' || cs.visibility === 'hidden') {
    return ['mobile options popover did not open'];
  }
  const vw = window.innerWidth;
  const r = panel.getBoundingClientRect();
  const issues = [];
  if (r.left < -1 || r.right > vw + 1) {
    issues.push(`mobile options popover clipped outside ${vw}px viewport (${Math.round(r.left)}..${Math.round(r.right)})`);
  }
  if (panel.scrollWidth > panel.clientWidth + 1) {
    issues.push(`mobile options popover overflows horizontally (${panel.scrollWidth}px > ${panel.clientWidth}px)`);
  }
  return issues;
}"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render a UI mock HTML artifact and audit layout, CSP, isolation, WCAG contrast, overlaps, nav links, states, and mobile controls."
    )
    parser.add_argument("html_file", help="Path to the self-contained HTML mock artifact")
    parser.add_argument("--out", required=True, help="Directory to save PNG screenshots and audit.json")
    parser.add_argument("--viewport", default="1440x900", help="Desktop viewport WxH (default: 1440x900)")
    parser.add_argument("--themes", default="light,dark", help="Comma-separated mock themes to capture")
    parser.add_argument("--states", default="populated", help="Comma-separated primary mock states to capture across all artboards")
    parser.add_argument(
        "--skip-extra-states",
        action="store_true",
        help="Skip automatic loading/empty/error state captures and audits on the first stateful artboard",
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
    all_empty_svgs: list[str] = []
    overflow_artboards: list[str] = []
    broken_nav_targets: list[dict] = []
    verified_nav_transitions = 0
    mobile_toolbar_ok = True
    mobile_toolbar_issues: list[str] = []

    duplicate_artboards: list[dict] = []
    duplicate_ids: list[dict] = []
    shell_mismatches: list[dict] = []
    css_isolation_violations: list[dict] = []

    def attach_page_listeners(target_page, prefix: str = "") -> None:
        tag = f"[{prefix}] " if prefix else ""
        target_page.on(
            "console",
            lambda msg: console_errors.append(f"{tag}{msg.text}") if msg.type == "error" else None,
        )
        target_page.on("pageerror", lambda err: page_errors.append(f"{tag}{err}"))
        target_page.on(
            "requestfailed",
            lambda req: failed_requests.append(f"{tag}{req.url} ({req.failure})"),
        )

    def install_csp_route(target_page) -> None:
        if args.allow_external:
            return

        def handle_route(route):
            url = route.request.url
            if url.startswith(("file://", "data:", "blob:")):
                route.continue_()
            elif is_allowed_external_url(url):
                route.continue_()
            else:
                if url not in unauthorized_urls:
                    unauthorized_urls.append(url)
                route.abort("blockedbyclient")

        target_page.route("**/*", handle_route)

    def record_audit_findings(aid: str, audit_res: dict) -> None:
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
        for svg in audit_res.get("emptySvgs", []):
            if svg not in all_empty_svgs:
                all_empty_svgs.append(svg)

    def focus_artboard_native(target_page, aid: str) -> None:
        target_page.evaluate(
            """(id) => {
              window.MockStudio.focus(id, { fit: false, zoom: 1 });
              if (typeof window.MockStudio.setFocusZoom === 'function') {
                window.MockStudio.setFocusZoom(1);
              }
            }""",
            aid,
        )

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": vw, "height": vh})
        attach_page_listeners(page)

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

        # Document & CSSOM isolation audit
        iso_res = page.evaluate(ISOLATION_AUDIT_JS, has_studio)
        duplicate_artboards = list(iso_res.get("duplicateArtboards", []))
        duplicate_ids = list(iso_res.get("duplicateIds", []))
        shell_mismatches = list(iso_res.get("shellMismatches", []))
        css_isolation_violations = list(iso_res.get("cssIsolationViolations", []))

        raw_artboard_ids = page.evaluate(
            "() => Array.from(document.querySelectorAll('[data-artboard]')).map(el => el.getAttribute('data-artboard'))"
        )
        # Preserve order while deduplicating for safe Playwright iteration
        artboard_ids: list[str] = []
        for aid in raw_artboard_ids:
            if aid and aid not in artboard_ids:
                artboard_ids.append(aid)
        artboard_id_set = set(artboard_ids)
        mismatched_board_ids = {m.get("boardId") for m in shell_mismatches if m.get("boardId")}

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
                        if aid in mismatched_board_ids:
                            continue
                        focus_artboard_native(page, aid)
                        page.wait_for_timeout(120)

                    board_loc = page.locator(f'[data-artboard="{aid}"]').first
                    suffix = f"-{state_name}" if state_name != "populated" else ""
                    shot_path = out_dir / f"focus-{aid}-{theme_name}{suffix}.png"
                    if board_loc.is_visible():
                        board_loc.screenshot(path=str(shot_path))
                        screenshots.append(str(shot_path))

                    audit_res = page.evaluate(DOM_AUDIT_JS, [aid, theme_name])
                    audit_res["theme"] = theme_name
                    audit_res["state"] = state_name
                    artboard_audits.append(audit_res)
                    record_audit_findings(aid, audit_res)

        # Extra UI states capture & audit (loading / empty / error) on the first artboard that defines [data-state-view]
        stateful_board_id = page.evaluate(
            """() => {
              for (const b of document.querySelectorAll('[data-artboard]')) {
                if (b.querySelector('[data-state-view]')) return b.getAttribute('data-artboard');
              }
              return null;
            }"""
        )
        if (
            has_studio
            and stateful_board_id
            and stateful_board_id not in mismatched_board_ids
            and not args.skip_extra_states
        ):
            base_theme = themes[0] if themes else "light"
            for extra_state in ("loading", "empty", "error"):
                if extra_state in states:
                    continue
                page.evaluate(
                    "([s, t]) => { window.MockStudio.setState(s); window.MockStudio.setTheme(t); }",
                    [extra_state, base_theme],
                )
                focus_artboard_native(page, stateful_board_id)
                page.wait_for_timeout(100)
                extra_shot = out_dir / f"focus-{stateful_board_id}-{base_theme}-{extra_state}.png"
                board_loc = page.locator(f'[data-artboard="{stateful_board_id}"]').first
                if board_loc.is_visible():
                    board_loc.screenshot(path=str(extra_shot))
                    screenshots.append(str(extra_shot))

                extra_audit = page.evaluate(DOM_AUDIT_JS, [stateful_board_id, base_theme])
                extra_audit["theme"] = base_theme
                extra_audit["state"] = extra_state
                artboard_audits.append(extra_audit)
                record_audit_findings(stateful_board_id, extra_audit)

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
            if (
                has_studio
                and src != tgt
                and src not in mismatched_board_ids
                and tgt not in mismatched_board_ids
                and (src, tgt) not in tested_pairs
            ):
                tested_pairs.add((src, tgt))
                focus_artboard_native(page, src)
                page.wait_for_timeout(60)
                btn = page.locator(f'[data-artboard="{src}"] [data-nav-target="{tgt}"]:visible').first
                if btn.count() > 0 and btn.is_visible():
                    try:
                        btn.click(timeout=3000)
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
                    except PlaywrightError as err:
                        broken_nav_targets.append(
                            {
                                "from": src,
                                "target": tgt,
                                "label": entry["label"],
                                "reason": f"click-failed: {str(err).splitlines()[0][:120]}",
                            }
                        )

        # Mobile 375x812 overview capture & studio toolbar/popover check
        if not args.skip_mobile:
            mpage = browser.new_page(
                viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True
            )
            attach_page_listeners(mpage, prefix="mobile")
            install_csp_route(mpage)
            mpage.goto(html_path.as_uri(), wait_until="networkidle")
            mpage.wait_for_timeout(200)
            mobile_has_studio = mpage.evaluate("() => Boolean(window.MockStudio)")
            if mobile_has_studio:
                mpage.evaluate("() => { window.MockStudio.showCanvas(); window.MockStudio.fit(); }")
                mpage.wait_for_timeout(180)
            mobile_shot = out_dir / "canvas-overview-mobile.png"
            mpage.screenshot(path=str(mobile_shot))
            screenshots.append(str(mobile_shot))

            mob_audit = mpage.evaluate(MOBILE_TOOLBAR_AUDIT_JS)
            mobile_toolbar_issues = list(mob_audit.get("issues", []))

            # Also verify mobile options popover opens cleanly within 375px viewport
            toggle_btn = mpage.locator('[data-action="toggle-mobile-controls"]')
            if toggle_btn.count() > 0 and toggle_btn.is_visible():
                try:
                    toggle_btn.click(timeout=2000)
                    mpage.wait_for_timeout(80)
                    mobile_toolbar_issues.extend(mpage.evaluate(MOBILE_POPOVER_AUDIT_JS))
                    toggle_btn.click(timeout=2000)
                except PlaywrightError as err:
                    mobile_toolbar_issues.append(
                        f"mobile options toggle failed: {str(err).splitlines()[0][:120]}"
                    )

            mobile_toolbar_ok = len(mobile_toolbar_issues) == 0
            mpage.close()

        browser.close()

    passed = (
        len(unauthorized_urls) == 0
        and len(console_errors) == 0
        and len(page_errors) == 0
        and len(failed_requests) == 0
        and len(duplicate_artboards) == 0
        and len(duplicate_ids) == 0
        and len(shell_mismatches) == 0
        and len(css_isolation_violations) == 0
        and len(overflow_artboards) == 0
        and len(all_tiny_text) == 0
        and len(all_tiny_targets) == 0
        and len(all_low_contrast) == 0
        and len(all_overlaps) == 0
        and len(all_broken_images) == 0
        and len(all_empty_svgs) == 0
        and len(broken_nav_targets) == 0
        and mobile_toolbar_ok
        and len(artboard_ids) > 0
    )

    report = {
        "htmlFile": str(html_path),
        "artboardCount": len(raw_artboard_ids),
        "artboards": raw_artboard_ids,
        "screenshots": screenshots,
        "unauthorizedExternalUrls": unauthorized_urls,
        "consoleErrors": console_errors,
        "pageErrors": page_errors,
        "failedRequests": failed_requests,
        "duplicateArtboards": duplicate_artboards,
        "duplicateIds": duplicate_ids,
        "shellMismatches": shell_mismatches,
        "cssIsolationViolations": css_isolation_violations,
        "overflowArtboards": overflow_artboards,
        "tinyText": all_tiny_text,
        "tinyTargets": all_tiny_targets,
        "lowContrast": all_low_contrast,
        "overlaps": all_overlaps,
        "brokenImages": all_broken_images,
        "emptySvgs": all_empty_svgs,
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
    print(f"Artboards ({len(raw_artboard_ids)}): {', '.join(a or '<empty>' for a in raw_artboard_ids)}")
    print(f"Verified nav transitions: {verified_nav_transitions} | Mobile toolbar OK: {mobile_toolbar_ok}")
    print(f"Audit passed: {passed}")
    if not passed:
        if unauthorized_urls:
            print(f"  - Disallowed external URLs: {unauthorized_urls}")
        if console_errors:
            print(f"  - Console errors: {console_errors}")
        if page_errors:
            print(f"  - Page errors: {page_errors}")
        if failed_requests:
            print(f"  - Failed requests: {failed_requests[:5]}")
        if duplicate_artboards:
            print(f"  - Duplicate artboards: {duplicate_artboards}")
        if duplicate_ids:
            print(f"  - Duplicate DOM IDs: {duplicate_ids[:5]}")
        if shell_mismatches:
            print(f"  - Shell/artboard mismatches: {shell_mismatches[:5]}")
        if css_isolation_violations:
            print(f"  - CSS isolation violations: {css_isolation_violations[:5]}")
        if overflow_artboards:
            print(f"  - Overflowing artboards: {overflow_artboards}")
        if all_tiny_text:
            print(f"  - Tiny text (<12px): {all_tiny_text[:5]}")
        if all_tiny_targets:
            print(f"  - Tiny mobile targets (<44x44px): {all_tiny_targets[:5]}")
        if all_low_contrast:
            print(f"  - Low WCAG contrast: {all_low_contrast[:5]}")
        if all_overlaps:
            print(f"  - Overlapping controls: {all_overlaps[:5]}")
        if all_broken_images:
            print(f"  - Broken images: {all_broken_images}")
        if all_empty_svgs:
            print(f"  - Empty 0x0 SVGs: {all_empty_svgs[:5]}")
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
