---
name: FORGE
description: Dark repository-investigation workspace whose state colours follow the steel-tempering scale.
colors:
  iron-950: "#0a0d12"
  iron-900: "#0e1218"
  iron-850: "#131821"
  iron-800: "#19202b"
  iron-750: "#1f2734"
  iron-700: "#283242"
  seam: "#222b38"
  seam-strong: "#313c4e"
  ash-50: "#f1f4f8"
  ash-100: "#e2e8f0"
  ash-300: "#b3bfcd"
  ash-500: "#8592a5"
  forge: "#ff7a2f"
  forge-hot: "#ffb347"
  straw: "#d4b35f"
  bronze: "#c58f58"
  violet: "#a088db"
  temper: "#6399e8"
  steel: "#a6c1df"
  crack: "#f0645a"
  diff-add: "#6fbf86"
typography:
  ui:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, Helvetica Neue, Arial, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.45
  title:
    fontFamily: "{typography.ui.fontFamily}"
    fontSize: "1.25rem"
    fontWeight: 600
  section:
    fontFamily: "{typography.ui.fontFamily}"
    fontSize: "0.9375rem"
    fontWeight: 600
  label:
    fontFamily: "{typography.ui.fontFamily}"
    fontSize: "0.6875rem"
    fontWeight: 600
    letterSpacing: "0.025em"
  code:
    fontFamily: "Cascadia Code, Cascadia Mono, Consolas, SF Mono, Menlo, Liberation Mono, monospace"
    fontSize: "0.75rem"
    lineHeight: 1.6
rounded:
  xs: "3px"
  sm: "4px"
  md: "6px"
  lg: "8px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
components:
  button-primary:
    backgroundColor: "{colors.temper}"
    textColor: "{colors.iron-950}"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 12px"
  button-primary-hover:
    backgroundColor: "{colors.steel}"
  button-secondary:
    backgroundColor: "{colors.iron-800}"
    textColor: "{colors.ash-100}"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 12px"
  button-danger:
    backgroundColor: "transparent"
    textColor: "{colors.crack}"
    rounded: "{rounded.md}"
    height: "32px"
  input:
    backgroundColor: "{colors.iron-950}"
    textColor: "{colors.ash-100}"
    rounded: "{rounded.md}"
    padding: "8px 12px"
  panel:
    backgroundColor: "{colors.iron-850}"
    rounded: "{rounded.lg}"
    padding: "20px"
  evidence-chip:
    backgroundColor: "{colors.temper}"
    textColor: "{colors.steel}"
    rounded: "{rounded.xs}"
    typography: "{typography.code}"
---

# Design System: FORGE

## Overview

**Creative North Star: "Claims are worked into tempered evidence."**

FORGE is a working surface for long investigation sessions in an unfamiliar repository. Its ground is
blue-black forged iron, its panels sit one step up, and they are divided by hairline seams rather than
shadows. Colour appears only to tell state. The state vocabulary comes from steel tempering: metal being
worked glows forge orange, then cools through straw, bronze and violet to tempered blue. In FORGE that
means "running" glows, "done or verified" is tempered blue, "cannot be supported" stays straw (unworked
metal), and failures crack red.

The layout is the standard developer-tool shell: a repository rail, a header with figures and tabs, a main
work column, and a right column for live agent activity over the code evidence. The world contributes
type, palette, density and one signature move, the heat line. It never supplies the layout or the controls.

**Key Characteristics:**
- Blue-black, never neutral grey; hairline seams, no decorative shadow.
- State colours on one physical scale (heat → temper), used for nothing else.
- One UI sans for everything; monospace only for code, paths and figures.
- Every citation is a clickable chip that opens the exact lines.

## Colors

### Primary
- **Temper blue** (`temper`, #6399e8): verified, done, supported, and the primary action. **Steel**
  (`steel`, #a6c1df) is its lighter sibling, used for selection, focus rings and links.

### Secondary
- **Forge orange** (`forge`, #ff7a2f) and **forge-hot** (#ffb347): something is being worked *right now*
  (a running station, indexing, live progress). Never used for anything finished.

### Tertiary
- **Straw** (#d4b35f) for caution, low confidence and unsupported claims; **bronze** (#c58f58) and
  **violet** (#a088db) for partial states, intermediate cooling and data series; **crack** (#f0645a) for
  failures and destructive actions; **diff-add** (#6fbf86) only for added lines in diffs.

### Neutral
- **Iron** 950→700 for grounds and raised surfaces (rail and code wells 950, ground 900, panels 850,
  hover and selection 800/750, strong fills 700). **Seam** and **seam-strong** for hairlines and control
  borders. **Ash** 50/100/300/500 for text, from headings down to tertiary labels (ash-500 is ≥ 4.5:1 on
  every iron surface).

### Named Rules
**The Heat Rule.** Forge orange means "being worked now" and nothing else. Selected tabs, past events and
decoration never use it.

**The Temper Rule.** A state colour is a position on the tempering scale. Do not introduce a colour that
is not on the scale for a state the scale already names.

## Typography

**UI font:** the platform UI sans (Segoe UI Variable on Windows, the system font elsewhere).
**Code font:** Cascadia Code / Consolas / SF Mono.

**Character:** a workhorse UI sans with tabular figures. Nothing is "display" type; rank comes from
weight and a tight 1.15 step.

### Hierarchy
- **Title** (600, 20px): view titles such as "Add a repository" and "System status".
- **Repository name** (600, 16px): the header.
- **Section** (600, 15px): headings inside a view.
- **Body** (400, 13–14px, line-height 1.45; answers 1.6, max 75ch).
- **Label** (600, 11px, uppercase, tracked 0.025em): panel headers, heat-line stations, claim kinds.
- **Code** (12px, line-height 1.6): snippets, diffs, paths, figures.

### Named Rules
**The One Gutter Rule.** Every code snippet uses the same 5ch line-number gutter and 1.6 line height, so
evidence from different files compares at one scale.

## Layout

App shell, which never scrolls as a document: the 248px rail (a drawer below 1024px) | the main column
(scrolls) | a 384px right column (432px from 1536px up) holding Agent activity (45%) over Evidence.
Below 1280px the right column stacks under the main column at fixed heights. Content inside views uses
24px padding; groups are separated by 24px with 8px inside. Composers sit above results, capped at 56rem.

## Elevation & Depth

Flat. Depth comes from the iron step (900 → 850 → 800) and 1px seams. The only shadow is on the mobile
navigation drawer (`8px 0 24px rgba(0,0,0,.4)`), where it separates an overlay.

## Shapes

Small radii: 3px for chips, code chips and focus rings; 6px for controls and code wells; 8px for panels.
Heat-line stations are 12px squares with a 3px radius, like ingots rather than dots. State dots are 8px circles.

## Components

### Buttons
32px high, 6px radius, 13px label. Primary is temper fill with dark text; secondary is iron-800 fill with
a seam-strong border; ghost is text only; danger is a crack outline only, always separated from primary
actions and confirmed inline ("Delete permanently" / "Keep").

### Chips (evidence citations)
`[E3]` renders as a 11px mono chip with a temper border on a 10% temper fill. Clicking it opens and
highlights the evidence card. Unknown ids render crack-red and struck through. Every model-written string
(answers, claims, root causes, fix notes, review findings) goes through the same citation renderer, so a
citation never shows as plain text. Lines a stack trace points at are tinted steel at 12% inside the
evidence snippet; code highlights are never forge orange.

### Cards / Containers
Panels are iron-850 with a seam border and 8px radius. Evidence cards expand on click to reveal scores and
the full snippet; the focused card takes a steel border.

### Inputs / Fields
Iron-950 wells, seam-strong border, hover ash-500, focus steel; forge-orange caret; labels 12px
semibold ash-300 above the field, hints 12px ash-500 below.

### Navigation
Rail items show a state dot (tempering scale), the name, and a source line. Tabs are 13px with an icon;
the selected tab is ash-50 with a 2px steel underline.

### Heat line (signature)
Workflow or indexing stations on one line: pending (hollow, seam-strong), active (forge, pulsing),
done (temper, after a one-time 1.4s cooling animation through the temper colours, played only when the
station is seen finishing during a live run; a finished run opened later renders at rest), failed (crack). A
re-investigation loop is drawn as a right-angled violet bracket over Research → Verify, labelled
"round n of m". Under `prefers-reduced-motion` the colours are shown without animation.

## Do's and Don'ts

### Do:
- **Do** show state with the tempering scale, and only with it.
- **Do** put a file path and line range on every piece of code shown.
- **Do** explain unavailable capabilities in place (missing API key, no Docker) instead of hiding controls.
- **Do** keep destructive actions outline-only, isolated, and confirmed inline.

### Don't:
- **Don't** use forge orange for selection, history or decoration (The Heat Rule).
- **Don't** add drop shadows to panels or cards; use the iron step and seams.
- **Don't** use monospace for prose or labels; it is reserved for code, paths and figures.
- **Don't** add eyebrow/kicker labels above headings, gradient text or coloured side stripes.
