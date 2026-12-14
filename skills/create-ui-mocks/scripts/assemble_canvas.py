#!/usr/bin/env python3
"""
Deterministic HTML fragment assembler for `create-ui-mocks`.

Validates 1..N scoped artboard fragments (each containing exactly one
`<style data-artboard-style="X">` and one `<section data-artboard="X">`) and
splices them cleanly into `assets/canvas-shell.html` with balanced `.artboard-shell`
wrappers and `.canvas-world.has-rows` / `.canvas-row` grouping.

Zero external dependencies (Python 3.9+ stdlib only).

Usage:
  python3 assemble_canvas.py style-a.html style-b.html style-c.html style-d.html \
      --title "Acme Workspace — Style Mocks" \
      --out docs/mocks/acme-style-mocks.html
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

FORBIDDEN_FRAGMENT_TAGS = frozenset(
    {"html", "head", "body", "script", "link", "iframe", "object", "embed", "meta"}
)
VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
FENCE_START_RE = re.compile(r"^\s*```[A-Za-z0-9_-]*\s*\n")
FENCE_END_RE = re.compile(r"\n\s*```\s*$")


class FragmentValidationError(ValueError):
    """Raised when an artboard fragment or template violates the assembly contract."""


@dataclass
class ParsedFragment:
    source: str
    artboard_id: str
    title: str
    device: str
    badge: str
    style_html: str
    section_html: str
    dom_ids: list[str]


def _line_offsets(text: str) -> list[int]:
    offsets = [0]
    for line in text.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _pos_to_index(offsets: list[int], pos: tuple[int, int]) -> int:
    line, col = pos
    if line - 1 < len(offsets):
        return offsets[line - 1] + col
    return offsets[-1]


def _strip_markdown_fences(raw: str) -> str:
    text = raw.strip()
    if FENCE_START_RE.match(text) and FENCE_END_RE.search(text):
        text = FENCE_START_RE.sub("", text, count=1)
        text = FENCE_END_RE.sub("", text, count=1)
    return text.strip()


def _derive_badge(attrs: dict[str, str]) -> str:
    explicit = (attrs.get("data-artboard-badge") or "").strip()
    if explicit:
        return explicit

    device = (attrs.get("data-device") or "desktop").strip().lower()
    device_label = {
        "desktop": "Desktop",
        "mobile": "Mobile",
        "tablet": "Tablet",
    }.get(device, device.capitalize() or "Desktop")

    style = attrs.get("style") or ""
    w_match = re.search(r"(?:^|;)\s*width\s*:\s*(\d+)px", style, re.I)
    h_match = re.search(r"(?:^|;)\s*(?:min-)?height\s*:\s*(\d+)px", style, re.I)
    if w_match and h_match:
        return f"{device_label} · {w_match.group(1)} × {h_match.group(1)}"
    if w_match:
        return f"{device_label} · {w_match.group(1)}px"
    return device_label


class _FragmentParser(HTMLParser):
    def __init__(self, text: str, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.text = text
        self.source = source
        self.offsets = _line_offsets(text)
        self._tag_stack: list[str] = []
        self.styles: list[tuple[dict[str, str], int, int]] = []
        self.sections: list[tuple[dict[str, str], int, int]] = []
        self.dom_ids: list[str] = []
        self.errors: list[str] = []

        self._cur_style: Optional[tuple[dict[str, str], int]] = None
        self._cur_section: Optional[tuple[dict[str, str], int, int]] = None

    def _idx(self) -> int:
        return _pos_to_index(self.offsets, self.getpos())

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower().startswith("doctype"):
            self.errors.append(f"{self.source}: forbidden <!DOCTYPE> inside fragment")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in FORBIDDEN_FRAGMENT_TAGS:
            self.errors.append(f"{self.source}: forbidden <{t}> tag inside fragment")

        if "id" in attr_map and attr_map["id"].strip():
            self.dom_ids.append(attr_map["id"].strip())

        start_idx = self._idx()

        if not self._tag_stack:
            if t == "style":
                self._cur_style = (attr_map, start_idx)
            elif t == "section":
                self._cur_section = (attr_map, start_idx, 1)
            else:
                self.errors.append(
                    f"{self.source}: unexpected top-level <{t}> tag (fragments may only contain <style> and <section>)"
                )
        else:
            if t == "style":
                self.errors.append(
                    f"{self.source}: forbidden nested <style> tag inside <{self._tag_stack[-1]}> (all styles must be in the single top-level <style data-artboard-style=\"...\">)"
                )
            elif self._cur_section is not None and t == "section":
                s_attrs, s_start, s_depth = self._cur_section
                self._cur_section = (s_attrs, s_start, s_depth + 1)

        if t not in VOID_TAGS:
            self._tag_stack.append(t)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in FORBIDDEN_FRAGMENT_TAGS:
            self.errors.append(f"{self.source}: forbidden <{t}/> tag inside fragment")
        if "id" in attr_map and attr_map["id"].strip():
            self.dom_ids.append(attr_map["id"].strip())
        if not self._tag_stack:
            self.errors.append(
                f"{self.source}: unexpected self-closing top-level <{t}/> tag"
            )
        elif t == "style":
            self.errors.append(f"{self.source}: forbidden nested <style/> tag")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in VOID_TAGS:
            return
        end_tag_start = self._idx()
        close_gt = self.text.find(">", end_tag_start)
        end_idx = (close_gt + 1) if close_gt != -1 else len(self.text)

        if not self._tag_stack:
            self.errors.append(f"{self.source}: unexpected closing </{t}> with no matching open tag")
            return

        if self._tag_stack[-1] != t:
            self.errors.append(
                f"{self.source}: mismatched closing </{t}> (expected </{self._tag_stack[-1]}>)"
            )
            return

        self._tag_stack.pop()

        if t == "style" and self._cur_style is not None and not self._tag_stack:
            attrs, start_idx = self._cur_style
            self.styles.append((attrs, start_idx, end_idx))
            self._cur_style = None
        elif t == "section" and self._cur_section is not None:
            s_attrs, s_start, s_depth = self._cur_section
            s_depth -= 1
            if s_depth == 0:
                self.sections.append((s_attrs, s_start, end_idx))
                self._cur_section = None
            else:
                self._cur_section = (s_attrs, s_start, s_depth)

    def handle_data(self, data: str) -> None:
        if not self._tag_stack and data.strip():
            preview = data.strip()[:40]
            self.errors.append(
                f"{self.source}: stray top-level text outside <style>/<section>: {preview!r}"
            )


def parse_fragment(raw_html: str, source: str = "<fragment>") -> ParsedFragment:
    cleaned = _strip_markdown_fences(raw_html)
    parser = _FragmentParser(cleaned, source)
    parser.feed(cleaned)
    parser.close()

    if parser._cur_style is not None:
        parser.errors.append(f"{source}: unclosed <style> tag")
    if parser._cur_section is not None:
        parser.errors.append(f"{source}: unclosed <section> tag")
    if parser._tag_stack:
        parser.errors.append(f"{source}: unclosed HTML tag(s): {parser._tag_stack}")
    if len(parser.styles) != 1:
        parser.errors.append(
            f"{source}: expected exactly 1 top-level <style> block, found {len(parser.styles)}"
        )
    if len(parser.sections) != 1:
        parser.errors.append(
            f"{source}: expected exactly 1 top-level <section> block, found {len(parser.sections)}"
        )

    if parser.errors:
        raise FragmentValidationError("\n".join(parser.errors))

    style_attrs, style_start, style_end = parser.styles[0]
    sec_attrs, sec_start, sec_end = parser.sections[0]

    style_id = (style_attrs.get("data-artboard-style") or "").strip()
    board_id = (sec_attrs.get("data-artboard") or "").strip()

    if not style_id:
        raise FragmentValidationError(
            f"{source}: <style> must declare data-artboard-style=\"<id>\""
        )
    if not board_id:
        raise FragmentValidationError(
            f"{source}: <section> must declare data-artboard=\"<id>\""
        )
    if not SAFE_ID_RE.match(board_id):
        raise FragmentValidationError(
            f"{source}: invalid data-artboard ID {board_id!r} (expected [A-Za-z0-9][A-Za-z0-9_-]*)"
        )
    if style_id != board_id:
        raise FragmentValidationError(
            f"{source}: data-artboard-style={style_id!r} does not match data-artboard={board_id!r}"
        )

    title = (sec_attrs.get("data-artboard-title") or board_id).strip()
    device = (sec_attrs.get("data-device") or "desktop").strip().lower()
    badge = _derive_badge(sec_attrs)

    return ParsedFragment(
        source=source,
        artboard_id=board_id,
        title=title,
        device=device,
        badge=badge,
        style_html=cleaned[style_start:style_end],
        section_html=cleaned[sec_start:sec_end],
        dom_ids=parser.dom_ids,
    )


class _CanvasWorldLocator(HTMLParser):
    """Finds the exact start/end character span of `<div ... data-canvas-world ...>...</div>`."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = _line_offsets(text)
        self.start_idx: Optional[int] = None
        self.end_idx: Optional[int] = None
        self._div_depth = 0

    def _idx(self) -> int:
        return _pos_to_index(self.offsets, self.getpos())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() != "div":
            return
        if self.end_idx is not None:
            return
        if self.start_idx is None:
            attr_names = {k.lower() for k, _ in attrs}
            if "data-canvas-world" in attr_names:
                self.start_idx = self._idx()
                self._div_depth = 1
        else:
            self._div_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "div" or self.start_idx is None or self.end_idx is not None:
            return
        self._div_depth -= 1
        if self._div_depth == 0:
            end_start = self._idx()
            close_gt = self.text.find(">", end_start)
            self.end_idx = (close_gt + 1) if close_gt != -1 else len(self.text)


def _render_shell_card(frag: ParsedFragment) -> str:
    esc_id = html.escape(frag.artboard_id, quote=True)
    esc_title = html.escape(frag.title, quote=False)
    esc_title_attr = html.escape(frag.title, quote=True)
    esc_badge = html.escape(frag.badge, quote=False)
    return (
        f'        <div class="artboard-shell" data-artboard-shell="{esc_id}">\n'
        f'          <div class="artboard-meta">\n'
        f'            <span class="artboard-title">{esc_title}</span>\n'
        f'            <span class="artboard-badge">{esc_badge}</span>\n'
        f'          </div>\n'
        f'          <div class="artboard-card" tabindex="0" role="button" aria-label="Open {esc_title_attr} in interactive mode">\n'
        f'            <span class="artboard-hover-cta">Click to interact →</span>\n'
        f"{frag.section_html}\n"
        f"          </div>\n"
        f"        </div>"
    )


def assemble_canvas(
    template_html: str,
    fragments: list[ParsedFragment],
    *,
    title: str,
    columns: Optional[int] = None,
    active_artboard: Optional[str] = None,
) -> str:
    if not fragments:
        raise FragmentValidationError("At least one artboard fragment is required.")

    # Cross-fragment uniqueness checks
    seen_boards: dict[str, str] = {}
    seen_dom_ids: dict[str, str] = {}
    for frag in fragments:
        if frag.artboard_id in seen_boards:
            raise FragmentValidationError(
                f"Duplicate data-artboard={frag.artboard_id!r} in {frag.source} "
                f"(already defined in {seen_boards[frag.artboard_id]})"
            )
        seen_boards[frag.artboard_id] = frag.source

        local_seen: set[str] = set()
        for dom_id in frag.dom_ids:
            if dom_id in local_seen:
                raise FragmentValidationError(
                    f"Duplicate DOM id={dom_id!r} within {frag.source}"
                )
            if dom_id in seen_dom_ids:
                raise FragmentValidationError(
                    f"Duplicate DOM id={dom_id!r} in {frag.source} "
                    f"(already defined in {seen_dom_ids[dom_id]})"
                )
            local_seen.add(dom_id)
            seen_dom_ids[dom_id] = frag.source

    active_id = active_artboard or fragments[0].artboard_id
    if active_id not in seen_boards:
        raise FragmentValidationError(
            f"--active={active_id!r} does not match any fragment artboard ID: {list(seen_boards)}"
        )

    # Locate canvas-world in template
    locator = _CanvasWorldLocator(template_html)
    locator.feed(template_html)
    locator.close()
    if locator.start_idx is None or locator.end_idx is None:
        raise FragmentValidationError(
            "Template does not contain a balanced <div ... data-canvas-world>...</div> container."
        )

    # Determine row grouping:
    # - Explicit --columns > 0 groups into .canvas-world.has-rows + .canvas-row chunks
    # - Default (columns is None): group 2-per-row when >= 4 fragments, flat row when <= 3
    use_columns = (2 if len(fragments) >= 4 else 0) if columns is None else columns
    if use_columns > 0 and len(fragments) > use_columns:
        rows: list[str] = []
        for idx in range(0, len(fragments), use_columns):
            chunk = fragments[idx : idx + use_columns]
            cards = "\n\n".join(_render_shell_card(f) for f in chunk)
            rows.append(f'        <div class="canvas-row">\n{cards}\n        </div>')
        world_html = (
            '<div class="canvas-world has-rows" data-canvas-world>\n'
            + "\n\n".join(rows)
            + "\n      </div>"
        )
    else:
        cards = "\n\n".join(_render_shell_card(f) for f in fragments)
        world_html = f'<div class="canvas-world" data-canvas-world>\n{cards}\n      </div>'

    out = template_html[: locator.start_idx] + world_html + template_html[locator.end_idx :]

    # Update title, project header, options header, and initial active artboard
    esc_title = html.escape(title, quote=False)
    out = re.sub(r"<title>.*?</title>", lambda _: f"<title>{esc_title}</title>", out, count=1, flags=re.S)
    out = re.sub(
        r'(<span[^>]*data-project-title[^>]*>).*?(</span>)',
        lambda m: f"{m.group(1)}{esc_title}{m.group(2)}",
        out,
        count=1,
        flags=re.S,
    )
    out = re.sub(
        r'(<span[^>]*data-options-title[^>]*>).*?(</span>)',
        lambda m: f"{m.group(1)}{esc_title}{m.group(2)}",
        out,
        count=1,
        flags=re.S,
    )
    out = re.sub(
        r'data-active-artboard="[^"]*"',
        f'data-active-artboard="{html.escape(active_id, quote=True)}"',
        out,
        count=1,
    )

    # Inject scoped <style> blocks right before the document's </head>
    head_close = out.lower().find("</head>")
    if head_close == -1:
        raise FragmentValidationError("Template is missing closing </head> tag.")
    merged_styles = "\n".join(f.style_html for f in fragments)
    out = out[:head_close] + "\n" + merged_styles + "\n" + out[head_close:]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate and assemble scoped artboard fragments into canvas-shell.html."
    )
    parser.add_argument(
        "fragments",
        nargs="+",
        help="Paths to scoped artboard fragment HTML files (in display order).",
    )
    parser.add_argument(
        "--template",
        default=str(Path(__file__).resolve().parent.parent / "assets" / "canvas-shell.html"),
        help="Path to canvas-shell.html template.",
    )
    parser.add_argument(
        "--title",
        required=True,
        help="Mock canvas title shown in <title> and studio toolbar.",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Destination path for the assembled self-contained HTML file.",
    )
    parser.add_argument(
        "--columns",
        type=int,
        default=None,
        help="Artboards per .canvas-row (0 = single flat row; default: 2 when >= 4 tiles, else flat).",
    )
    parser.add_argument(
        "--active",
        default=None,
        help="Initial data-active-artboard ID (defaults to first fragment).",
    )
    args = parser.parse_args()

    template_path = Path(args.template).resolve()
    if not template_path.exists():
        print(f"ERROR: Template not found: {template_path}", file=sys.stderr)
        return 2

    parsed: list[ParsedFragment] = []
    try:
        for frag_arg in args.fragments:
            frag_path = Path(frag_arg).resolve()
            if not frag_path.exists():
                raise FragmentValidationError(f"Fragment file not found: {frag_path}")
            parsed.append(
                parse_fragment(frag_path.read_text(encoding="utf-8"), source=str(frag_path))
            )

        assembled = assemble_canvas(
            template_path.read_text(encoding="utf-8"),
            parsed,
            title=args.title,
            columns=args.columns,
            active_artboard=args.active,
        )
    except FragmentValidationError as exc:
        print(f"ASSEMBLY FAILED:\n{exc}", file=sys.stderr)
        return 1

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(assembled, encoding="utf-8")
    ids = ", ".join(f.artboard_id for f in parsed)
    print(f"Assembled {len(parsed)} artboard(s) [{ids}] -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
