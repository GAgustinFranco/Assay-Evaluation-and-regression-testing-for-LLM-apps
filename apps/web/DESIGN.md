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
- Motion: `--duration-fast` 120ms (color), `--duration-press` 160ms, menus 160ms in and 120ms out, drawer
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
   Project names in the switcher menu get two lines, because they often differ only at the end.
8. At 767px and below, the runs and measurements tables turn into stacked rows. Touch targets are 44px on
   coarse pointers.
9. A skeleton has the same rows and heights as the page it stands for. Messages that arrive late (form errors)
   go below the button, so nothing moves under the pointer.

```
+-----------+------------------------------------------+
| Assay     | Page title                    [primary]  |
| project ▾ | one-line description                     |
|           | ---------------------------------------- |
| ▌Runs     | table / cards, left-aligned              |
|  Compare  |                                          |
|  ...      |                                          |
| account ▴ |                                          |
+-----------+------------------------------------------+
```

## Shell

- The sidebar reads from scope to place to person: project at the top, sections in the middle, account at the foot.
  Only the section list scrolls. There is no top bar on wide screens.
- Below 1024px the sidebar is a drawer and a top bar shows the menu button and the current project. Beside a
  sidebar the measurements table needs that width.
- Menus (`menu.tsx`) are disclosures: Escape closes and returns focus, leaving with Tab closes, arrows move. Moving
  through projects never switches; only a click or Enter does. Opened from the keyboard, they do not animate.
- The project list gets a filter above 8 projects and is plain text when there is only one.
- Section icons are 16px line drawings of what the page does. The overview icon is an interval.

## What v2 changed, and why

- Kept: the touchstone idea, the palette and IBM Plex. They come from the subject and hold up in both themes.
- Dropped: one-bar bar charts and metric tiles. A bar chart with a single bar says less than its number, and the
  same figures were shown three times. An interval on a scale shows value and uncertainty together.
- Dropped: the decorative gradient on the login page. It now shows real case-study results.
- Rejected: the blue and amber palette with Fira fonts suggested by `ui-ux-pro-max`; it is a stock dashboard look.

## What T32b changed in the shell and login

- The top bar on wide screens is gone: it held only two controls and cost a row on every page.
- A native select became a menu, because arrow keys on a closed select switched the project by accident.
- Switching project on a detail page goes to that section's list, since the item belongs to the old project.
- On small screens the login form comes before the measurements. The password can be shown.

## What T33b changed in runs

- Results are grouped by case, weakest first, because the question on a run page is "which cases went wrong?". One
  small bar per repetition shows whether a case is always bad or only sometimes. 25 cases per page.
- Scores that are not intervals use ink (`--score-mark` on `--score-track`: 11.79 light, 10.40 dark), so gold still
  means only "95% interval". For the same reason a selected category is grey, not gold.
- A score of zero is a thin line and a missing score is an outline: they are different facts.
- Category means are dots against the run's mean, on the same 0 to 1 scale as the metrics. They have no interval, so
  the text says that small categories vary a lot. They appear when the run ends, so a live page does not grow above
  the results being read.
- The streak gold in dark mode is lighter than the `dataviz` lightness band. Kept: it is the brand color, it has 7.67
  contrast, and every interval is also printed as numbers.

## What T34 changed in datasets and prompts

- Detail pages read top to bottom as: versions, the content of the chosen version, then the forms that make a new one.
- The diff is one column with two line numbers and a sign, so it fits a phone and does not rely on color. Changed words
  are marked inside the line; long unchanged stretches fold.
- A CSV is checked in the browser before it is sent. Problems are listed by row and column, and nothing is imported
  until all are fixed. Replacing or keeping the current cases is a visible choice with its consequence written under it.
- Field errors (`field.tsx`) sit under their field. They appear on submit, not on blur, so nobody is told off while still
  typing; after that they follow the typing. The first wrong field gets focus and typed text is never lost.
- Text over 4 lines is cut with "Show all N characters" (`long-text.tsx`), because a title tooltip does not work on touch.
- A template identical to the version it starts from cannot be saved: it would add a version with no change.
- Lists live in a `(list)` route group, so their skeleton does not show while a detail page loads.

## What T35 changed in compare, review and calibration

- Blind means absent, not hidden. Run, model, judge score, failed checks and error text are not in the page or in any
  response until the reviewer has picked. The server checks the stored pick before it sends them, and the pick then locks.
- Known limit: which run is A is worked out from public ids, so someone who reads the code could compute it. It stops
  bias, not a reviewer who sets out to cheat.
- Totals are off until asked for, because they hint at which run is winning. Review names runs by id and date, not model.
- One sheet per case: question and expected answer on top, A and B side by side, the pick below. Equal repetitions merge.
- Shortcuts are printed inside the buttons they press and can be switched off (WCAG 2.1.4). Touch screens hide them.
  Nothing animates on a key press.
- The label bar sticks to the bottom of the screen. Its messages sit over the end of the text, so no button moves.
- The confusion matrix is one neutral ramp by share of the row, with the count and percentage printed. The diagonal is
  outlined, so agreement does not depend on shade. Gold stays for intervals and selection.
- Calibration opens with a sentence that states the result; the tables under it are the evidence.
- Exception to title case, which the web guidelines ask for: this app uses sentence case everywhere.

## What T36 changed in the playground and case study

- One button is Run and then Stop, in the same place, so focus and pointer never have to move. It swaps with no fade.
- The answer box and the measurements have a fixed size from the start. Nothing on the page moves while text arrives.
- The box follows the text until the reader scrolls up, and follows again near the end.
- Every ending has its own words, placed where the text stops: stopped, cut off, token limit, failed, signed out.
  Partial text always stays and can be copied.
- The status badge announces each step to screen readers, not each token. Numbers that were not measured show a dash.
- The loading screen reuses the form's texts and sizes, so the real form lands exactly on top of it.
- The case study opens with its conclusion and the six scores behind it. The headline is a claim only while the data in
  the report supports it; otherwise it falls back to a neutral title.
- Interval streaks are the only chart, all differences share one scale, and every value is also printed. The weak
  agreement between judge and person sits under the first chart, not in a footnote.
- Reading widths there are in em, not ch: a ch changes with the web font, and that moved the whole page.
- Exceptions to the web guidelines: sentence case, as everywhere, and no warning on leaving the playground, because the page
  says that nothing is stored.

## What T37 changed after auditing every page

- "Try again" uses Next's `retry`, which asks the server for the data again. It used to redraw the same error.
- A failed request is an error, never an empty list. An API that is down, an unknown address and an unknown run each have
  their own screen.
- Skeletons on the page use the border color, and on a card the sunken one, so they show in dark mode too. The review
  skeleton includes the "Outputs" field.
- All reading widths are in em, not ch, so no page moves when the web font arrives.
- A long interval breaks between its two numbers, never inside one or over the next column. A middle 0 on a scale stays
  under the zero line. Values too small to print read "<+$0.00001" or ">−$0.00001".
- On touch screens, links that stand alone and rows of the review queue are 44px tall, a pressed row or link shows it, and
  number fields open the number keyboard.
- Fields default to `autocomplete="off"`; the login form sets its own values.
- Accepted as they are: a skeleton cannot know how many rows will come; case previews are cut without a `title` because the
  row opens the full text; native selects cut long names; the skip link is 36px because only a keyboard reaches it; with
  text (not page) zoom at 200%, some lists scroll sideways by up to 16px.

## Review against generic "AI app" defaults

- First draft kept the old indigo accent (`#3B5BDB`) on grey: that is the stock SaaS dashboard. Replaced
  with the touchstone/gold pairing taken from assaying itself.
- First draft used Inter + JetBrains Mono: the default pair for any dev tool. Switched to the Plex family,
  which fits an engineering instrument and keeps sans/mono visibly related but distinct.
- Rejected pill badges with soft shadows on every card (SaaS card kit). Badges are small rectangular
  stamps; cards are flat; only floating layers get shadow.
- Avoided cream backgrounds, near-black + acid accent, all-caps eyebrows, "→" in buttons and mono labels.
