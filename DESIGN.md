---
name: FORGE
description: Dark repository-investigation workspace whose state colours follow the steel-tempering scale.
colors:
  iron-950: "#090d14"
  iron-900: "#0d121b"
  iron-850: "#121a27"
  iron-800: "#182234"
  iron-750: "#1f2b40"
  iron-700: "#293751"
  seam: "#212d40"
  seam-strong: "#33435c"
  ash-50: "#f1f4f8"
  ash-100: "#e2e8f0"
  ash-300: "#b3bfcd"
  ash-500: "#8a98ad"
  forge: "#ff7a2f"
  forge-hot: "#ffb347"
  straw: "#dcbc66"
  bronze: "#c58f58"
  violet: "#a78fe2"
  temper: "#6a9ff0"
  sea: "#62bf8f"
  steel: "#a6c1df"
  crack: "#f26d63"
  file-code: "#5b93ea"
  file-test: "#dd6f9f"
  file-doc: "#c48f2a"
  file-config: "#7f8ea4"
  code-keyword: "#b79cf2"
  code-string: "#93cba6"
  code-number: "#dcbc66"
  code-type: "#7fcbd6"
  code-name: "#8fbcf7"
  code-decorator: "#dda27a"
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
    backgroundColor: "{colors.file-code}"
    textColor: "{colors.file-code}"
    rounded: "{rounded.xs}"
    typography: "{typography.code}"
---

# Design System: FORGE

## Overview

**Creative North Star: "Claims are worked into tempered evidence."**

FORGE is a working surface for long investigation sessions in an unfamiliar repository. Its ground is
blue-black forged iron, its panels sit one step up, and they are divided by hairline seams rather than
shadows. Colour answers a question or it is not there: how is it going, what kind of file is it, or what can
I press. The state vocabulary comes from steel tempering: metal being worked glows forge orange, then cools
through straw, bronze, violet and blue to sea green. In FORGE that means "running" glows, "done or verified"
is sea green, "cannot be supported" stays straw (unworked metal), and failures crack red.

The layout is the standard developer-tool shell: a repository rail, a header with figures and tabs, a main
work column, and a right column for live agent activity over the code evidence. The world contributes
type, palette, density and two signature moves, the heat line and the code map. It never supplies the
layout or the controls.

**Key Characteristics:**
- Blue-black, never neutral grey; hairline seams, no decorative shadow.
- State colours on one physical scale (heat → sea green), used for nothing else.
- One colour per kind of file (code, test, doc, config), the same everywhere a file is named.
- One UI sans for everything; monospace only for code, paths and figures.
- Every citation is a clickable chip that opens the exact lines.

## Colors

### Primary
- **Temper blue** (`temper`, #6a9ff0): what you can press or have picked: the primary action, the selected
  tab. **Steel** (`steel`, #a6c1df) is its lighter sibling, used for links, focus rings and code names in prose.
- **Sea green** (`sea`, #62bf8f): done, verified, supported, passed, cited, and added lines in diffs. It used
  to share temper blue with buttons and links, so "finished" and "clickable" looked the same.

### Secondary
- **Forge orange** (`forge`, #ff7a2f) and **forge-hot** (#ffb347): something is being worked *right now*
  (a running station, indexing, live progress). Never used for anything finished.

### Tertiary
- **Straw** (#dcbc66) for caution, low confidence and unsupported claims; **violet** (#a78fe2) for partial
  states; **bronze** (#c58f58) only while a station cools; **crack** (#f26d63) for failures and destructive
  actions.

### Kinds of file
- **Code** #5b93ea, **test** #dd6f9f, **doc** #c48f2a, **config** #7f8ea4. Drawn as a small square (an ingot)
  beside a path, as the colour of a file on the map, and as the colour of a citation, so an answer that leans on
  tests or docs shows it. The rules match the retriever's own code-first ranking (`source_roles.py`).
- The three hues were checked on iron-900 in every pair, including simulated colour-blind vision; a fourth hue
  could not pass, which is why config is slate and why tasks (Ask, Debug, …) have icons and no colour.

### Syntax
- Six soft tones on iron-950 (keyword, string, number, type, defined name, decorator), all ≥ 8:1; comments in
  ash-500 italic. Only inside code wells.

### Neutral
- **Iron** 950→700 for grounds and raised surfaces (rail and code wells 950, ground 900, panels 850,
  hover and selection 800/750, strong fills 700). **Seam** and **seam-strong** for hairlines and control
  borders. **Ash** 50/100/300/500 for text, from headings down to tertiary labels (ash-500 is ≥ 4.5:1 on
  every iron surface).

### Named Rules
**The Heat Rule.** Forge orange means "being worked now" and nothing else. Selected tabs, past events and
decoration never use it. A replay may show it, because the reader pressed play on that moment and the
scrubber says so.

**The Shape Rule.** Squares say what a file is; dots, icons and words say how something went. The two never
swap, so gold on a square is documentation and yellow on a notice is caution.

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
`[E3]` renders as a 11px mono chip in the colour of the file it points at (code, test, doc or config), on a 12%
fill of the same. Its evidence card carries the same colour on its id. Clicking it opens and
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
the selected tab is ash-50 with a temper icon and a 2px temper underline.

### Heat line (signature)
Workflow or indexing stations on one line: pending (hollow, seam-strong), active (forge, pulsing),
done (sea green, after a one-time 1.4s cooling animation through the temper colours, played only when the
station is seen finishing during a live run; a finished run opened later renders at rest), failed (crack). A
re-investigation loop is drawn as a right-angled violet bracket over Research → Verify, labelled
"round n of m". Under `prefers-reduced-motion` the colours are shown without animation.

### Code map (signature)
The repository on a canvas: one ingot per file, one smooth plate per folder, hairlines for resolved imports and
calls. Size is lines; brightness is how many files use it; documents and config are small and packed close.
Browsing, hue is the kind of file, a plate takes 7% of the hue most of its files have, and a dependency is drawn
in the hue of the file that depends. The key in the corner doubles as a filter for one kind. During a run or its
replay those hues drain to plain steel and only state is coloured: forge = being read now, violet = read earlier,
sea = cited in the answer, ash-500 = read but not cited. The two vocabularies are never on the map together. Files near the
pointer catch the light; the file in focus shows its dependencies with beads running from the file that
depends to the one it depends on. The layout is deterministic, so a repository always looks the same. It
stops drawing at rest, off screen and under reduced motion. Every file is also reachable in the file tree
and by arrow keys.

### Investigation stage
While a run is live the map is large and leads, under one plain sentence naming the current step. When it
finishes, cited files settle to sea green, the map folds to one line and the answer arrives in reading order.
Past runs open folded, with a replay and a scrubber that also drive the heat line and the activity list.

### Command palette
Ctrl+K from anywhere: screens, repositories, past runs, files and symbols in one ranked list. Shortcuts are
shown beside the commands they repeat.

## Motion

Things travel or settle; nothing bounces and nothing loops except live work. Feedback is 130–180ms, screen
changes 150ms with the tab line and an opened run's title travelling (view transitions), folds 420ms, all on
`cubic-bezier(0.16, 1, 0.3, 1)`. Entrances play for a run that finishes while you watch, never for an old
one. Under `prefers-reduced-motion` every change is immediate and state colours remain.

## Do's and Don'ts

### Do:
- **Do** show state with the tempering scale, and only with it.
- **Do** put the file's square beside its path in any new list of files.
- **Do** put a file path and line range on every piece of code shown.
- **Do** explain unavailable capabilities in place (missing API key, no Docker) instead of hiding controls.
- **Do** keep destructive actions outline-only, isolated, and confirmed inline.

### Don't:
- **Don't** give a new category its own hue without checking it against the others; use an icon and a label.
- **Don't** use forge orange for selection, history or decoration (The Heat Rule).
- **Don't** add drop shadows to panels or cards; use the iron step and seams.
- **Don't** use monospace for prose or labels; it is reserved for code, paths and figures.
- **Don't** add eyebrow/kicker labels above headings, gradient text or coloured side stripes.
