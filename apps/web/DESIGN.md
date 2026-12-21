# Assay design foundation

Assay is a bench instrument for engineers who test LLM apps: runs, datasets, comparisons, human review,
calibration. The name comes from metal assaying, where a sample is streaked on a dark touchstone and judged
by its trace. The UI borrows that idea: a calm slate-and-paper instrument, and one **gold streak** that marks
what is selected, focused or measured. Everything else stays quiet so numbers can be read.

## Color

Base palette (tokens in `app/globals.css`, dark mode via `prefers-color-scheme`).

| Role | Token | Light | Dark |
| --- | --- | --- | --- |
| Paper (page) | `--bg` | `#F3F5F4` | `#111614` |
| Sheet (surface) | `--surface` | `#FFFFFF` | `#181F1C` |
| Touchstone ink (text, primary button) | `--text` | `#1A2421` | `#E4EAE7` |
| Graphite (secondary text) | `--muted` | `#5B6763` | `#93A09B` |
| Rule (borders) | `--border` | `#D9DFDC` | `#2B3531` |
| Streak gold (accent fill, focus, chart bars) | `--accent` | `#B47A1C` | `#DDA640` |

Derived: `--accent-text` (gold that passes 4.5:1 as text: `#835710` / `#E9BC63`), `--surface-sunken`,
`--border-strong`. Status colors are separate from the accent so "selected" never reads as "passed":
`--success` `#2E7A4E`/`#6CCB93`, `--error` `#B3261E`/`#FF8A80`, `--info` `#2B65A8`/`#86B4EC`,
`--warning` (same family as gold). Each has a `-bg` tint for badges and diff rows.

## Type

- **IBM Plex Sans** (400/500/600) for all UI text: engineered, neutral, real tabular figures.
- **IBM Plex Mono** (400/500) only for code, prompts, diffs, IDs and hashes; never for decorative labels.
- Scale (px): 12 · 13 · 15 (base) · 17 · 21 · 26 · 32. Body line-height 1.55, headings 1.2–1.3.
- Weights: 400 body, 500 controls and table headers, 600 headings. No all-caps labels, no eyebrows.
- Numbers in tables, badges and stats use `font-variant-numeric: tabular-nums`.
- **Sentence case everywhere** (buttons, headings, nav). This deliberately overrides the Title Case advice of
  `web-design-guidelines`: sentence case reads calmer in a dense tool and matches the `frontend-design` rule.

## Space, radius, shadow, motion

- Spacing on a 4px grid: `--space-1..8` = 4, 8, 12, 16, 20, 24, 32, 48.
- Radius by hierarchy, not one value for all: `--radius-sm` 4px (controls, badges, code),
  `--radius-md` 6px (cards, tables), `--radius-lg` 10px (dialogs/overlays only).
- Shadows only for things that float (tooltips, menus): `--shadow-overlay`. Cards are flat with a rule.
- Motion: `--duration-fast` 120ms (color/background), `--duration-base` 200ms (open/expand), easing
  `--ease-out` `cubic-bezier(0.2, 0, 0, 1)`. Buttons press to `scale(0.98)`. No entrance animations.
  `prefers-reduced-motion: reduce` removes transitions and transforms.

## Layout principles

1. Left-aligned, single reading edge. Tables and forms align to the same left gutter; numbers right-align.
2. Density over decoration: 15px base, compact table rows, no hero blocks inside the app.
3. Gold is a trace, not a theme: active nav item, focus ring, selected row bar, chart bars, CI points.
   Never a background wash, never body text.
4. Structure carries meaning: a border separates real groups; cards are for distinct objects, not every block.
5. Status is always text + color (badge label), never color alone.

```
+----------+-------------------------------------------+
| Assay    | project ▾                        user  out |
|          +-------------------------------------------+
| ▌Runs    | Page title                     [primary]  |
|  Datasets| one-line description                      |
|  Prompts | ----------------------------------------- |
|  ...     | table / cards, left-aligned               |
+----------+-------------------------------------------+
```

## Review against generic "AI app" defaults

- First draft kept the old indigo accent (`#3B5BDB`) on grey: that is the stock SaaS dashboard. Replaced
  with the touchstone/gold pairing taken from assaying itself.
- First draft used Inter + JetBrains Mono: the default pair for any dev tool. Switched to the Plex family,
  which fits an engineering instrument and keeps sans/mono visibly related but distinct.
- Rejected pill badges with soft shadows on every card (SaaS card kit). Badges are small rectangular
  stamps; cards are flat; only floating layers get shadow.
- Avoided cream backgrounds, near-black + acid accent, all-caps eyebrows, "→" in buttons and mono labels.
