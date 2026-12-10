---
name: create-ui-mocks
description: Use when designing, mocking, or prototyping user interfaces, themes, tab layouts, icons, typography, spacing, or visual directions before writing application code, or when asked for a realistic UI mock, wireframe, style tile, or visual canvas artifact.
license: MIT
---

# Create UI Mocks

## Overview

Lock down information architecture, visual theme, tab layouts, iconography, typography, and spacing in realistic, interactive HTML canvas artifacts **before writing production code**—starting with rendered **Style Mocks** to settle the theme (and Web vs. Mobile framing) before building full pages, and verifying every render via automated DOM/WCAG/nav audits + independent visual critique until both UI/UX rigor and creativity pass.

**Violating the letter of these gates is violating their spirit.**

**Bundled Resources:** Read `assets/canvas-shell.html`, `scripts/render_mock.py`, `references/critique-rubric.md`, and `references/critic-prompt.md` from this skill's directory (or via your runtime's skill-resource tool) before building. Optionally combine with `ui-design-craft` and `data-visualization-craft` if installed in your runtime.

---

## Stage 1: 95% Certainty Discovery Gate (MANDATORY)

<HARD-GATE>
Do NOT write mock HTML, scaffold artboards, or pick unconfirmed layouts until you have ~95% certainty about what the user wants and have surfaced every potential misconception.
</HARD-GATE>

Before mocking, inspect any existing workspace/codebase for brand tokens, routes, or screenshots first. Then verify you have concrete answers across all 6 dimensions:

| Dimension | Must Be Clear Before Mocking |
|---|---|
| **1. Surface & Devices** | Web (desktop), Mobile app, Tablet, or Both; target frame dimensions. |
| **2. Tabs & Navigation IA** | Top-level tabs/routes, logical grouping, and primary user flow order. |
| **3. Core Content & Density** | What each tab must display and do (dense workbench vs. calm editorial vs. focused mobile flow). |
| **4. Visual Direction** | Aesthetic mood, palette temperature, light/dark priority, references loved or hated. |
| **5. Existing Constraints** | Greenfield vs. matching an existing codebase, brand colors, or component library. |
| **6. Scope & Non-Goals** | Must-have screens/states for this pass vs. intentionally out of scope. |

**Rules for Stage 1:**
- Ask concise, specific questions (grouped cleanly or one high-leverage round at a time) targeting only what is missing or ambiguous—flagging any likely misconception explicitly.
- **Do NOT offer an early "want me to just dive in?" opt-out** on an underspecified request. Time pressure makes wrong assumptions *more* costly, not less.
- Only skip remaining questions if the user explicitly replies telling you to assume defaults *after* you have stated the specific assumptions you will make.
- Once aligned, confirm a brief **IA & Art Direction Contract** (tabs list, artboard sizes, icon style, visual directions to explore) before building.

---

## Stage 2: Style Mocks & Theme Lock (BEFORE Main Pages — MANDATORY)

<HARD-GATE>
Do NOT build the full multi-page/multi-tab UI screens until you have rendered **Style Mocks** to lock in the visual theme, visually verified them yourself, and received user approval on the theme direction.
</HARD-GATE>

Before drafting main pages, confirm whether the user wants **Web (desktop), Mobile, or Both** versions for the style mocks and upcoming full screens (so style tiles showcase the right tab bar, density, and touch ergonomics from the start). Then build a **Style Mock Canvas** (`<name>-style-mocks.html`, starting from `assets/canvas-shell.html`):
- **Artboards:** Create **2–3 distinct style tile artboards** side by side on the canvas (e.g., `style-a`, `style-b`, `style-c`), or **1** detailed style tile if the user supplied an exact existing brand palette/design system to match—framed for Web, Mobile, or Both per the user's choice.
- **Each Style Tile MUST showcase (with live Light + Dark `--mock-*` token support via the studio toolbar):**
  1. **Color Palette Swatches:** Background, surface, subtle, border, primary/secondary/muted ink, accent, and semantic status tokens (with hex/token labels).
  2. **Typography Scale & Rhythm:** Display headline, section heading, body copy, metadata (`>= 12px` floor), and `tabular-nums` metric sample.
  3. **Tab Bar & Icon Specimen:** A real sample of the planned tab/nav bar (top/sidebar for Web, bottom tab bar for Mobile, or both) using unified inline `<svg viewBox="0 0 24 24">` icons (one stroke weight, `linecap="round"`, `linejoin="round"`, paired with labels).
  4. **Core Primitives & Domain Vignette:** Primary/secondary/ghost buttons, input field, badge/pill, card elevation/border treatment, and one compact realistic product snippet so the theme feels tangible—not an abstract swatch sheet.
- **Self-Render & Verify First:** Run `scripts/render_mock.py` on `<name>-style-mocks.html`, inspect `audit.json` (WCAG contrast, overlaps, CSP, mobile toolbar) and open `canvas-overview.png`, `canvas-overview-mobile.png`, and every `focus-<style>-<theme>.png` with your image-viewing tool. Revise anything weak before presenting.
- **Lock Theme & Target Form Factor:** Present the Style Mock artifact and ask the user to:
  1. Pick a style direction (or blend elements—e.g., *"Palette from Style B + tab bar & density from Style A"*), AND
  2. Confirm whether the Stage 3 full pages should be **Web (desktop), Mobile, or Both**.
  Proceed to Stage 3 **only** after both are locked.

---

## Stage 3: Build the Full Multi-Page Canvas Artifact (Using the Locked Theme)

Construct the full mock (`<name>-ui-mocks.html`) as a **single self-contained `.html` file** starting from `assets/canvas-shell.html`, carrying forward the **exact locked Stage 2 theme tokens, typography scale, spacing rhythm, border radii, tab treatment, icon style, and chosen Web/Mobile/Both form factor**.

- **Where to save:** In artifact-enabled runtimes (e.g., Antigravity), save it in the Artifact Directory as a user-facing artifact (`UserFacing: true`, `RequestFeedback: false`). On CLI/IDE runtimes (Claude Code, Cursor, Codex, etc.), save it to a clean preview path such as `docs/mocks/<name>-ui-mocks.html` (or the user's preferred folder).

**Required Artifact Contract (in order):**
1. **Dual-Mode Studio Shell (Desktop + Mobile):** Preserve `canvas-shell.html`'s pan/zoom Canvas overview (`data-mode="canvas"`), click-any-artboard into zoomable 1:1 Interactive Focus mode (`data-mode="focus"`), mobile-responsive controls (collapsible options popover, floating bottom zoom pill, vertical mobile canvas stacking, safe Focus fit-to-width, and two-finger pinch-to-zoom), Light/Dark mock theme toggle (`data-mock-theme`), and UI State switcher (`data-mock-state`).
2. **Locked Theme Tokens:** Keep every color inside the approved `--mock-*` Light and Dark CSS variables (never default `#f8fafc` + `#2563eb`, and never drift from Stage 2's locked palette/radii).
3. **Cohesive Artboards:** Create one `<section data-artboard="<id>" data-artboard-title="..." data-device="desktop|mobile|tablet">` per primary tab/screen (wrap into `.canvas-world.has-rows` + `.canvas-row` groups of 2–3 when building 4+ artboards, or group Web row + Mobile row when building both). Wire all tab bars, nav links, and primary transitions with `data-nav-target="<id>"` so clicking inside Focus mode navigates live.
4. **Unified Iconography & Type:** Reuse the locked `24×24` inline SVG icon style across every screen; enforce `>= 12px` minimum text and `tabular-nums` on aligned metrics.
5. **Complete State Matrix:** Wire `data-state-view="populated|loading|empty|error"` inside core artboards with realistic domain copy (zero Lorem Ipsum / generic placeholders).
6. **Self-Contained & CSP-Safe by Default:** Never link external Google Fonts, icon CDNs (`unpkg.com`, `cdn.jsdelivr.net`), or remote image URLs—they fail offline and are blocked in sandboxed artifact viewers. The **only** external script permitted by default is `https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js` (publicly served and artifact-CSP-allowlisted). Use tuned system font stacks, inline SVG artwork/charts, or embedded data URIs.

---

## Stage 4: Autonomous Render → Independent Critique → Revise Loop (MANDATORY)

<HARD-GATE>
Never hand over a UI mock artifact without running `scripts/render_mock.py`, visually inspecting the rendered PNGs via your image-viewing tool, AND passing an independent critique covering UI/UX rigor, Theme Fidelity, and Creativity (`>= 4/5`).
</HARD-GATE>

Read `references/critique-rubric.md` and `references/critic-prompt.md`. **Recommended budget: up to 4 revision rounds** (minimum 1 full critique-and-revise pass):

1. **Render & Comprehensive Audit:** Run the bundled Playwright script via interpreter (`python3`):
   ```bash
   python3 <skill_dir>/scripts/render_mock.py <mock.html> --out <tmp_or_scratch>/mock-qa
   ```
   By default this captures desktop `canvas-overview.png`, mobile `375×812` `canvas-overview-mobile.png`, Light + Dark focus PNGs for every artboard, and `loading`/`empty`/`error` state PNGs, and outputs `audit.json` checking **CSP, console/page errors, overflow, `< 12px` text, programmatic WCAG 2.1 contrast (`>= 4.5:1` / `>= 3:1`), overlapping controls, live `data-nav-target` transitions, mobile touch targets, and mobile toolbar layout**.
   *(If Playwright is unavailable, install via `pip install playwright && playwright install chromium`, or render locally and capture screenshots via your runtime's browser tool / headless Chrome.)*
2. **Inspect Actual Pixels:** Open `canvas-overview.png`, `canvas-overview-mobile.png`, every `focus-<id>-<theme>.png`, and the state PNGs using your image-viewing tool (e.g., `view_file` / `Read`). Read `audit.json`.
3. **Independent Critic Pass (Anti-Bias Gate):**
   - Before sign-off (and whenever unsure whether Creativity `>= 4/5`), dispatch a **fresh read-only critic subagent** using `references/critic-prompt.md` with the IA contract, locked Stage 2 theme, `audit.json`, and rendered PNG paths.
   - *(On single-agent runtimes without subagents, run the exact structured audit from `references/critic-prompt.md` as a cold-eyes pass.)*
4. **Revise & Re-Verify:** Fix every `audit.json` failure, rigor/theme defect, and critic finding, re-run `render_mock.py`, and re-verify on **fresh** screenshots until the critic returns **`PASS`**.
5. **Recommended Round Limit & Escalation:** Aim to converge within the **recommended 4 rounds**. If after 4 rounds you or the independent critic are **still not confident** that UI/UX rigor, Theme Fidelity, and Creativity (`>= 4/5`) meet the bar, **stop, show the current renders plus the specific remaining gaps, and ask the user for permission to run additional revision rounds** (do not silently ship an unconfident mock or loop indefinitely without asking).

---

## Stage 5: Pre-Code Handoff

Deliver the full `.html` mock artifact to the user with:
- A concise summary of the **locked theme, Web/Mobile scope, tab architecture, automated audit results, and what was refined across render/critic rounds**.
- An explicit invitation to pan the canvas (on desktop or mobile), click into screens to test tab transitions/themes/states, and approve (or request tweaks) **before writing production code**.

---

## Rationalization Table & Red Flags

| Rationalization | Reality |
|---|---|
| "User is in a hurry—offer to skip questions and guess" | Guessing wrong tabs/surface wastes time. Clarify misconceptions first; only use defaults if the user explicitly says so *after* seeing your assumptions. |
| "Skip Style Mocks and build all main pages straight away—it's faster" | Re-theming 5 full pages after the user dislikes the vibe costs 3× more work than locking a Style Mock first. Render & lock the theme (and Web/Mobile scope) in Stage 2 first. |
| "I read the HTML/CSS carefully—skip rendering" | Static reading misses Tailwind specificity bugs, WCAG contrast failures, overlaps, broken nav targets, and bland composition. Render and inspect pixels. |
| "Round 1 passed `audit.json`, so ship it without a critic pass" | Clean DOM audit ≠ strong UX or creative craft, and builders are biased toward their own first draft. Run the independent critic (`references/critic-prompt.md`). |
| "Round 4 finished—ship it even though it still looks mediocre" | 4 rounds is a recommended budget, not a license to ship weak work. Show progress + gaps and ask the user for permission to run more rounds. |
| "Google Fonts / Lucide CDN will look nicer" | External CDNs fail offline and are blocked by sandboxed artifact CSPs. Keep mocks 100% self-contained. |

**Red Flags — STOP Immediately:**
- Writing HTML before confirming surface, tabs, content density, and visual direction
- Offering "want me to just dive in?" before clearing open misconceptions
- Building full multi-tab pages before rendering and locking Stage 2 Style Mocks (including Web vs. Mobile choice) with the user
- Skipping the independent critic pass (`references/critic-prompt.md`) or shipping after 4 rounds when not confident without asking permission for more rounds
- Using `https://fonts.googleapis.com`, `unpkg.com`, `cdn.jsdelivr.net`, or remote image URLs
- Claiming a mock "looks great" or "creative" without inspecting fresh PNG renders via your image-viewing tool
