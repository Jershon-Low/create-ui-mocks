# UI Mock Self-Critique Rubric

Run this rubric against `audit.json` and the **actual rendered PNG screenshots** (opened with your image-viewing tool, e.g., `view_file` / `Read`) after every `render_mock.py` pass—both for **Stage 2 Style Mocks** and **Stage 4 Full-Page Mocks**. Never evaluate from HTML/CSS source alone.

---

## Stage 2 Quick Check (Style Mocks Before Main Pages)

Before showing Style Mocks to the user, verify on the rendered Light + Dark + Mobile screenshots:
- Artboards match the user's chosen form factor (**Web, Mobile, or Both**) and show real **color swatches, typography scale, tab bar + icon specimen, core buttons/inputs/cards, and a compact domain vignette** (never bare color squares).
- Multiple style tiles (`2–3` default directions, or `4` when using the opt-in parallel theming workflow) share the same domain vignette & tab parity while remaining **genuinely distinct** in neutral temperature, density, typography, and personality—with zero CSS/token bleed between tiles in Light or Dark mode.
- `audit.json` reports `"passed": true`: programmatic WCAG 2.1 contrast (`>= 4.5:1` normal / `>= 3.0:1` large) in both Light and Dark modes, `cssIsolationViolations: []`, `duplicateIds: []`, `duplicateArtboards: []`, `shellMismatches: []`, `tinyTargets: []`, `emptySvgs: []`, zero overlaps, and clean mobile toolbar/popover layout.

---

## Part 1: UI/UX Rigor & Theme Fidelity Gates (All Mandatory)

| Dimension | Pass Criteria | Common Failure to Catch |
|---|---|---|
| **Theme Fidelity** | Every full-page artboard strictly follows the locked Stage 2 Style Mock `--mock-*` tokens, typography scale, radii, elevation, and tab treatment. | Drifting accent colors, mixed corner radii, or ignoring the approved style tile. |
| **Tab & Navigation Logic** | Tabs map to distinct user mental models in workflow order; active state is unmistakable; 1 clear primary CTA per screen; `audit.json` confirms `brokenNavTargets: []` and—for **Stage 3/4 full-page mocks only**—live `verifiedNavTransitions > 0` *(Stage 2 style mocks omit `data-nav-target` on specimen tabs)*. | Duplicate/overlapping tabs ("Dashboard" + "Overview"), competing primary buttons, dead `data-nav-target` links. |
| **Iconography Coherence** | Inline SVGs share one `24×24` grid, stroke weight (`1.75` or `2`), linecap/linejoin, and optical size (`16–20px`); primary nav tabs always pair icons with clear labels. | Mixing filled & thin icons randomly, emojis used as UI icons, unlabeled mystery icons. |
| **Typography & Spacing Rhythm** | Clear 4-step scale (display, heading, body, meta); `>= 12px` floor everywhere; `tabular-nums` on aligned numbers/times/prices; disciplined `4/8/12/16/24/32px` rhythm with generous padding and zero overlapping controls (`overlaps: []`). | Cramped `p-2` cards, inconsistent gutter widths, tiny `10px` badges, colliding buttons/labels. |
| **WCAG Contrast & Dual Polarity** | `audit.json` confirms `lowContrast: []` (`>= 4.5:1` normal text, `>= 3.0:1` large text) in **both** Light and Dark modes; every color routed through `--mock-*` tokens. | Washed-out gray muted copy, low-contrast accent buttons, hardcoded dark/light classes breaking the opposite theme. |
| **Realistic Content & All 4 States** | Domain-accurate names, numbers, dates, and microcopy (zero Lorem Ipsum / "Item 1"); `populated`, `loading`, `empty`, and `error` PNGs inspected visually with zero state bleed. | Placeholder text, identical repeated rows, missing or broken skeleton/empty/error UI. |
| **Artifact, Mobile & CSP Integrity** | `audit.json` reports `"passed": true`: zero unauthorized external URLs, zero console/page/request errors, zero CSSOM isolation or duplicate-ID/artboard/shell violations, zero broken images or empty `0×0` SVGs, zero horizontal overflow, mobile targets `>= 44×44px` (`tinyTargets: []`), and `mobileToolbarOk: true` verified on `canvas-overview-mobile.png`. | Blocked Google Fonts/Lucide CDN links, unscoped CSS bleed, clipped sidebars, tiny mobile buttons, cramped mobile toolbar. |

---

## Part 2: Creativity & Visual Direction Rubric (Score 1–5 Each; All Must Be >= 4)

| Dimension | 1–2 (Reject & Redesign) | 4–5 (Ship-Ready) |
|---|---|---|
| **Product-Authentic Palette & Voice** | Default `#f8fafc` + `#2563eb` SaaS clone or generic dark slate + neon purple. | Deliberate neutral temperature (warm paper, studio charcoal, mineral ink, forest stone) and accent tailored to the domain. |
| **Signature Craft Detail** | Generic KPI cards + plain table stacked identically across every tab. | At least one memorable, domain-specific visual focal point per core screen (e.g., bespoke inline SVG chart/waveform, tactile ledger dividers, rich timeline/calendar layout, asymmetric master-detail workspace). |
| **Restraint & 2-Second Clarity** | Visual noise: pulsing eyebrow pills, gradient headlines, glowing colored borders, 3-deep nested cards, decorative icons everywhere. | Calm hierarchy where eye lands on the hero content and primary action within 2 seconds; whitespace does structural work. |
| **Cross-Canvas Family Cohesion** | Each artboard feels like a different designer built it; mismatched chrome, radii, or density. | Zoomed out on `canvas-overview.png` and `canvas-overview-mobile.png`, all artboards read as one unmistakable, cohesive product suite. |

---

## Iteration Loop Protocol (Min 1 Pass · Recommended up to 4 Rounds)

1. **Inspect Pixels & Audit:** Read `audit.json` and open `canvas-overview.png`, `canvas-overview-mobile.png`, every `focus-<id>-<theme>.png`, and `loading`/`empty`/`error` state PNGs with your image-viewing tool.
2. **Force Real Critique on Round 1:** List at least **3 concrete defects or creative upgrades** visible in the rendered screenshots. Never rubber-stamp Round 1 without scrutiny.
3. **Independent Critic Verification:** Before signing off, dispatch a fresh read-only critic subagent using `references/critic-prompt.md` (or run its structured cold-eyes pass on single-agent runtimes) on the fresh screenshots and `audit.json`.
4. **Revise & Re-Render:** Apply targeted fixes for every audit failure and critic finding, re-run `scripts/render_mock.py`, and re-inspect the **fresh** screenshots.
5. **Exit Gate & Permission Escalation:**
   - **Ship** ONLY when `audit.json` has `"passed": true`, every Part 1 UI/UX Rigor & Theme Fidelity gate passes, AND the independent critic returns **`PASS`** (all Part 2 Creativity scores `>= 4/5`).
   - **If still not confident after the recommended 4 rounds:** Pause, present the latest rendered progress and the specific remaining gaps, and **ask the user for permission to run additional revision rounds**.
