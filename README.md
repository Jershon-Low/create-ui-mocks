# create-ui-mocks

An open [Agent Skill](https://agentskills.io) that guides AI coding agents to design, build, render, and visually self-critique realistic, near-final UI mocks in a **dual-mode Figma-style pan/zoom + 1:1 interactive HTML canvas** before writing production application code—locking in **Style Mocks & Theme** first before designing full pages.

Works across **Antigravity, Claude Code, Codex, Cursor, VS Code/Copilot, Gemini CLI**, and any agent supporting the `agentskills.io` specification.

## Workflow

When coding agents jump straight into app code, they often produce illogical tab layouts, inconsistent icons, cramped spacing, or generic SaaS templates. `create-ui-mocks` enforces a 5-stage pre-code design workflow:

1. **95% Certainty Discovery Gate** — Eliminates ambiguity across 6 dimensions (surface/devices, tab/nav IA, core content & density, visual direction, existing constraints, scope/non-goals) before drafting any HTML.
2. **Style Mocks & Theme Lock (Before Main Pages)** — Confirms **Web (desktop), Mobile, or Both** framing and renders a Style Exploration Canvas showing Light/Dark palette tokens, typography scale, tab bar + icon specimens, core primitives, and a domain vignette:
   - **Default Single-Agent Pass:** `2–3` distinct style tiles (or `1` exact-match tile when matching an existing brand system).
   - **Opt-In 4-Agent Parallel Theming (`references/theme-designer-prompt.md` + `scripts/assemble_canvas.py`):** On greenfield explorations in subagent-capable runtimes, users can opt in to spawning 4 parallel design agents with pre-assigned orthogonal briefs and a shared Style Tile Parity Spec; the orchestrator deterministically validates and merges the 4 strictly scoped fragments via `scripts/assemble_canvas.py` into one 2×2 canvas (`.canvas-world.has-rows` + `.canvas-row`) and runs a single `render_mock.py` QA pass (falling back seamlessly to the single-agent flow if declined or unsupported).
   Self-verifies contrast/craft via screenshots and locks the chosen theme & target platform(s) with the user *before* building full pages.
3. **Dual-Mode Full-Page Canvas (`assets/canvas-shell.html`)** — Builds every tab/screen using the locked theme inside a self-contained, CSP-safe drafting board that works cleanly on both **desktop and mobile**:
   - **Canvas Mode:** Pan & zoom overview of all screens side by side on desktop (stacked vertically on narrow phones for readability), with mousewheel and two-finger touch pinch-to-zoom.
   - **Interactive 1:1 Focus Mode:** Click/tap any artboard to zoom into full interactive mode (auto-fitting width on phones without clipping) with live `data-nav-target` tab switching, `+`/`−`/`Fit`/pinch zoom, Light/Dark isolated theme toggle, and `Populated`/`Loading`/`Empty`/`Error` state switcher (`Escape` returns to canvas).
   - **Mobile-Ready Controls:** Responsive compact top bar with a collapsible options popover (State + Theme) and a thumb-friendly floating bottom zoom pill with `44×44px` touch targets on coarse pointers.
4. **Autonomous Render → Independent Critique → Revise Loop (`scripts/render_mock.py` + `references/critique-rubric.md` + `references/critic-prompt.md`)** — Captures desktop `canvas-overview.png`, mobile `375×812` `canvas-overview-mobile.png`, 1:1 per-artboard Light/Dark screenshots, and `loading`/`empty`/`error` state renders via Playwright; programmatically audits CSP, console/page/request errors, CSSOM scoping isolation, duplicate IDs/artboards, shell mismatches, overflow, `< 12px` text, WCAG 2.1 contrast (`>= 4.5:1` / `>= 3:1`, including modern `oklch`/`color-mix` colors and opacity), overlapping controls, empty SVGs, live `data-nav-target` transitions, mobile `>= 44×44px` touch targets, and mobile toolbar/popover layout; then runs an **independent read-only critic pass** (recommended up to 4 rounds—asking the user for permission to run more rounds if not yet confident).
5. **Pre-Code Handoff** — Presents the verified interactive canvas for sign-off before coding functionality.

## Installation

### Via `skills.sh` (`npx skills`)
```bash
npx skills add Jershon-Low/create-ui-mocks
# Or install globally across projects:
npx skills add Jershon-Low/create-ui-mocks -g
```

### Via GitHub CLI (`gh skill`)
```bash
gh skill install Jershon-Low/create-ui-mocks create-ui-mocks
```

### Manual Installation
Copy `skills/create-ui-mocks/` into your agent's skills directory (for example `~/.agents/skills/create-ui-mocks` or `~/.claude/skills/create-ui-mocks`).

## Prerequisites for Automated Visual Self-Critique

`scripts/render_mock.py` uses Python 3.9+ and Playwright Chromium (`scripts/assemble_canvas.py` uses only the Python standard library):

```bash
pip install playwright
playwright install chromium
```

Example manual runs:
```bash
python3 skills/create-ui-mocks/scripts/assemble_canvas.py style-a.html style-b.html style-c.html style-d.html --title "Style Mocks" --out ./style-mocks.html
python3 skills/create-ui-mocks/scripts/render_mock.py ./style-mocks.html --out ./mock-qa --strict
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
