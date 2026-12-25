# Assay design foundation

Assay is a bench instrument for engineers who test LLM apps: runs, datasets, comparisons, human review,
calibration. The name comes from metal assaying, where a sample is streaked on a dark touchstone and judged
by its trace. The UI borrows that idea: a calm slate-and-paper instrument, and one **gold streak**.

Since v2 (T31b) the streak is the data, not an ornament: a gold bar drawn from the low to the high end of a
confidence interval, with a dark mark at the mean, on a scale that starts at 0. It is the same drawing on the
overview, the run page and the login page (`Streak` in `app/(app)/runs/measurements.tsx`). Gold also marks the
selected nav item and the focus ring. Everything else stays quiet so numbers can be read.

## Color

Base palette (tokens in `app/globals.css`, dark mode via `prefers-color-scheme`).

| Role | Token | Light | Dark |
| --- | --- | --- | --- |
| Paper (page) | `--bg` | `#F3F5F4` | `#111614` |
| Sheet (surface) | `--surface` | `#FFFFFF` | `#181F1C` |
| Touchstone ink (text, primary button) | `--text` | `#1A2421` | `#E4EAE7` |
| Graphite (secondary text) | `--muted` | `#5B6763` | `#93A09B` |
| Rule (borders) | `--border` | `#D9DFDC` | `#2B3531` |
| Streak gold (intervals, active nav bar) | `--accent` | `#B47A1C` | `#DDA640` |

Derived: `--accent-text` (gold that passes 4.5:1 as text, also the focus ring: `#835710` / `#E9BC63`),
`--surface-sunken`, `--border-strong`, `--control-border` (inputs: `#7A8782` / `#6C7B75`). Status colors are separate from the accent so "selected" never reads as "passed":
`--success` `#2B7449`/`#6CCB93`, `--error` `#B3261E`/`#FF8A80`, `--info` `#2B65A8`/`#86B4EC`,
`--warning` (same family as gold). Each has a `-bg` tint for badges and diff rows.

Progress bars are neutral grey with a red failed part, because progress is not a measurement.

Measured contrast (WCAG 2 ratio, light / dark). T31 only estimated these; two values failed and were changed.

| Pair | Needs | Light | Dark |
| --- | --- | --- | --- |
| Success text on its tint (was 4.49 in light) | 4.5 | 4.87 | passes |
| Input border on page (was 1.82 / 1.79) | 3 | 3.42 | 4.12 |
| Input border on surface | 3 | 3.74 | 3.78 |
| Muted text on sunken surface | 4.5 | 5.03 | 6.97 |
| Focus ring, lowest of page and surface | 3 | 5.38 | 9.46 |
| Streak on surface | 3 | 3.66 | 7.67 |
| Failed part of progress | 3 | 5.58 | 5.32 |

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
- Motion: `--duration-fast` 120ms (color), `--duration-press` 160ms, `--duration-base` 200ms (menus), drawer
  250ms in and 200ms out. Easing `--ease-out` `cubic-bezier(0.23, 1, 0.32, 1)`; the drawer has `--ease-drawer`.
  Everything pressable goes to `scale(0.97)`. Hover styles only apply to a mouse
  (`(hover: hover) and (pointer: fine)`), so they never stick after a tap. No entrance animations on content.
  `prefers-reduced-motion: reduce` removes movement and keeps color changes.

## Layout principles

1. Left-aligned, single reading edge. Tables and forms align to the same left gutter; numbers right-align.
2. Density over decoration: 15px base, compact table rows, no hero blocks inside the app.
3. Gold is a trace, not a theme: intervals, active nav item, focus ring, selected row bar.
   Never a page wash, never body text.
4. Structure carries meaning: a border separates real groups; cards are for distinct objects, not every block.
5. Status is always shape + text + color: each run status has its own icon, so it survives color blindness.
6. A number appears once per screen. The run page has one measurements table, not tiles + charts + table.
7. Long names truncate on one line with the full value in `title`; numbers and dates never truncate or wrap.
8. At 767px and below, the runs and measurements tables turn into stacked rows. Touch targets are 44px on
   coarse pointers.
9. A skeleton has the same rows and heights as the page it stands for. Messages that arrive late (form errors)
   go below the button, so nothing moves under the pointer.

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

## What v2 changed, and why

- Kept: the touchstone idea, the palette and IBM Plex. They come from the subject and hold up in both themes.
- Dropped: one-bar bar charts and metric tiles. A bar chart with a single bar says less than its number, and the
  same figures were shown three times. An interval on a scale shows value and uncertainty together.
- Dropped: the decorative gradient on the login page. It now shows real case-study results.
- Rejected: the blue and amber palette with Fira fonts suggested by `ui-ux-pro-max`; it is a stock dashboard look.

## Review against generic "AI app" defaults

- First draft kept the old indigo accent (`#3B5BDB`) on grey: that is the stock SaaS dashboard. Replaced
  with the touchstone/gold pairing taken from assaying itself.
- First draft used Inter + JetBrains Mono: the default pair for any dev tool. Switched to the Plex family,
  which fits an engineering instrument and keeps sans/mono visibly related but distinct.
- Rejected pill badges with soft shadows on every card (SaaS card kit). Badges are small rectangular
  stamps; cards are flat; only floating layers get shadow.
- Avoided cream backgrounds, near-black + acid accent, all-caps eyebrows, "→" in buttons and mono labels.
