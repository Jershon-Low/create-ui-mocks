# UI Mock Self-Critique Rubric

Run this rubric against the **actual rendered PNG screenshots** (opened with your image-viewing tool, e.g., `view_file` / `Read`) after every `render_mock.py` pass—both for **Stage 2 Style Mocks** and **Stage 3–4 Full-Page Mocks**. Never evaluate from HTML/CSS source alone.

---

## Stage 2 Quick Check (Style Mocks Before Main Pages)

Before showing Style Mocks to the user, verify on the rendered Light + Dark screenshots:
- Each style tile shows real **color swatches, typography scale, tab bar + icon specimen, core buttons/inputs/cards, and a compact domain vignette** (never bare color squares).
- Multiple style tiles (2–3 directions) are **genuinely distinct** in neutral temperature, density, and personality—not the same layout with a swapped accent hex.
- Both Light and Dark modes meet `>= 4.5:1` text contrast and `>= 3:1` control/border contrast.

---

## Part 1: UI/UX Rigor Gates (All Mandatory)

| Dimension | Pass Criteria | Common Failure to Catch |
|---|---|---|
| **Theme Fidelity** | Every full-page artboard strictly follows the locked Stage 2 Style Mock `--mock-*` tokens, typography scale, radii, elevation, and tab treatment. | Drifting accent colors, mixed corner radii, or ignoring the approved style tile. |
| **Tab & Navigation Logic** | Tabs map to distinct user mental models in workflow order; active state is unmistakable; 1 clear primary CTA per screen; `data-nav-target` transitions work across all tabs. | Duplicate/overlapping tabs ("Dashboard" + "Overview"), competing primary buttons, dead tab clicks. |
| **Iconography Coherence** | Inline SVGs share one `24×24` grid, stroke weight (`1.75` or `2`), linecap/linejoin, and optical size (`16–20px`); primary nav tabs always pair icons with clear labels. | Mixing filled & thin icons randomly, emojis used as UI icons, unlabeled mystery icons. |
| **Typography & Spacing Rhythm** | Clear 4-step scale (display, heading, body, meta); `>= 12px` floor everywhere; `tabular-nums` on aligned numbers/times/prices; disciplined `4/8/12/16/24/32px` rhythm with generous padding. | Cramped `p-2` cards, inconsistent gutter widths, tiny `10px` badges, misaligned numeric columns. |
| **Contrast & Dual Polarity** | Body/muted text `>= 4.5:1`, borders/controls `>= 3:1` in **both** Light and Dark modes; every color routed through `--mock-*` tokens. | Washed-out gray-on-white muted copy, hardcoded dark/light classes breaking the opposite theme. |
| **Realistic Content & States** | Domain-accurate names, numbers, dates, and microcopy (zero Lorem Ipsum / "Item 1"); `populated`, `loading`, `empty`, and `error` views wired via `data-state-view`. | Placeholder text, identical repeated rows, missing skeleton/empty/error states. |
| **Artifact & CSP Integrity** | `audit.json` reports `passed: true`: zero unauthorized external URLs, zero console/JS errors, zero broken images, zero horizontal overflow, mobile targets `>= 44×44px`. | Blocked Google Fonts/Lucide CDN links, clipped sidebars or horizontal scroll inside artboards. |

---

## Part 2: Creativity & Visual Direction Rubric (Score 1–5 Each; All Must Be >= 4)

| Dimension | 1–2 (Reject & Redesign) | 4–5 (Ship-Ready) |
|---|---|---|
| **Product-Authentic Palette & Voice** | Default `#f8fafc` + `#2563eb` SaaS clone or generic dark slate + neon purple. | Deliberate neutral temperature (warm paper, studio charcoal, mineral ink, forest stone) and accent tailored to the domain. |
| **Signature Craft Detail** | Generic KPI cards + plain table stacked identically across every tab. | At least one memorable, domain-specific visual focal point per core screen (e.g., bespoke inline SVG chart/waveform, tactile ledger dividers, rich timeline/calendar layout, asymmetric master-detail workspace). |
| **Restraint & 2-Second Clarity** | Visual noise: pulsing eyebrow pills, gradient headlines, glowing colored borders, 3-deep nested cards, decorative icons everywhere. | Calm hierarchy where eye lands on the hero content and primary action within 2 seconds; whitespace does structural work. |
| **Cross-Canvas Family Cohesion** | Each artboard feels like a different designer built it; mismatched chrome, radii, or density. | Zoomed out on `canvas-overview.png`, all artboards read as one unmistakable, cohesive product suite. |

---

## Iteration Loop Protocol (Min 1 Critique Pass, Max 4 Rounds)

1. **Inspect Pixels:** Open `canvas-overview.png` and every `focus-<id>-<theme>.png` with your image-viewing tool (e.g., `view_file` / `Read`).
2. **Force Real Critique on Round 1:** List at least **3 concrete defects or creative upgrades** visible in the rendered screenshots (layout balance, spacing tighten/loosen, tab label clarity, icon weight, dark-mode contrast, or upgrading a generic block into a bespoke domain component). Never rubber-stamp Round 1 without scrutiny.
3. **Revise & Re-Render:** Apply targeted fixes to the HTML mock, re-run `scripts/render_mock.py`, and open the **fresh** screenshots via your image-viewing tool.
4. **Exit Gate:** Deliver the artifact ONLY when:
   - `audit.json` has `"passed": true`,
   - Every Part 1 UI/UX Rigor gate passes on the latest screenshots, AND
   - Every Part 2 Creativity dimension scores `>= 4/5` on the latest screenshots.
