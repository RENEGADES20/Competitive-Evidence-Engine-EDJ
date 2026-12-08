# Architecture page

A user opens Architecture from the top navigation and sees how the engine answers a question:
the W11 pipeline (ADR-021) as a diagram of data, code steps and AI steps. Hovering over a box,
or moving to it with the Tab key, opens a box that says what the module does, whether AI or code
does it, and the rule it enforces. The same text is listed under the diagram. It replaced the
Design component gallery (#270). The text comes from `src/cee/app/architecture.py`, which also
gives the README diagram its labels.

## Sub-features

- `arch-nav`: the top navigation shows Ask, Coverage, Architecture; no Design.
- `arch-diagram`: every module of `architecture.py` is drawn as a box (`#node-<id>`), with a
  legend (Data, Code step, AI step, AI + code step) and the line "AI reads and writes; code
  decides and checks."
- `arch-hover`: hovering a box shows its explanation (`#tip-<id>`): the kind, what it does, who
  does it, the rule. No box is open before a hover.
- `arch-focus`: Tab moves focus to the next box (`tabindex="0"`), and the focused box shows the
  same explanation.
- `arch-list`: under the diagram, a numbered list holds every module with the same text.
- `arch-phone`: on a touch phone (no hover, up to 600 px) the diagram is not a scaled canvas: the boxes stack in one
  column (a heading per stage, a short line between steps), with no overlap and no sideways scroll; a tap opens a
  box's explanation inside it and a second tap closes it. A desktop window of any width keeps the canvas.
- `arch-colours`: the page always uses its light colours (the app's theme is pinned to light), also when the device
  is in dark mode: the summary line, legend and module list are never in the page's background colour.
- `arch-clean`: no firm figures, no script, no network fetch; `/design` no longer serves the
  Design gallery.

## How to get to it (user POV)

- Click "Architecture" in the top navigation, or open `/architecture`.

## Driving it

Preconditions: baseline (the page reads no database; the footer does).

- **Open.** Go to `<app>/architecture`. Wait for "Every module" and `#node-F`. The nav has an
  "Architecture" link and no "Design" link.
- **Diagram.** For each module in `architecture.MODULES`, exactly one `#node-<id>` and its label in
  the page text. No `#tip-*` is visible yet.
- **Hover.** Hover `#node-F` (Search). `#tip-F` is visible and its text holds "CODE STEP", the
  module's `does` and its `rule` ("Hard filters live in SQL: ...").
- **Keyboard.** Move the mouse away, focus `#node-C` (Re-search), press Tab. Focus is on
  `#node-M` (Evidence matrix), `#tip-M` is visible and holds its `rule`.
- **List.** `ol.arch-list` has one item per module, each holding that module's rule.
- **No figures.** The page text has no `$<digit>`, "billion" or "million" figure.
- **Phone.** In a new browser context (390x844, `has_touch`, `is_mobile`, `color_scheme="dark"`) open
  `/architecture`. `.arch-principle`, `.arch-legend` and `.arch-list` text is not the `stApp` background colour; no
  two `.arch-node` boxes overlap, each is below the one before, `.arch-wrap` does not scroll sideways (screenshot).
  Tap `#node-P > b`: `#tip-P` shows inside the box; tap again: hidden; tap again: shown (screenshot).
- **Narrow desktop.** In the normal page, dark colour scheme, viewport 500x900: `#node-I` is still
  `position:absolute` and the stage frames show (the canvas, not the phone layout). Restore.
- **Old address.** `<app>/design` does not show "Design language".

README images: `python scripts/verify_cee.py shots` (after `launch`) saves answer, source, gap and
architecture (Search hovered) into the run's `shots/` folder and copies them to `docs/assets/`.

## Gotchas

- `st.html` drops inline SVG, so the arrows and group frames are plain `div`s; a later change that
  draws SVG will render nothing. The explanation boxes are CSS only (`:hover`, `:focus`); there is
  no JavaScript and no iframe, so the driver needs no frame handling.
- The explanation opens beside the box (right of the two left columns, left of the two right
  ones) so it is never clipped by the diagram's scroll area. In the phone layout it opens inside the box instead.
- The phone layout is `@media (hover:none) and (pointer:coarse) and (max-width:PHONE_W)`, so only touch phones get
  it; its rules sit at the end of the style block so they win over the canvas rules of the same specificity. The
  preview pane's mobile emulation fires two clicks per click on a label (it opens and closes at once); Playwright's
  `tap()` in a touch context fires one, as a phone does.
- iPhone Safari enlarges text inside blocks wider than the screen unless `html` sets `-webkit-text-size-adjust:100%`
  (`components.CSS`; Streamlit sets it on `body` only). Chromium does not do this, so the driver cannot show it.
- `inner_text` of a hidden explanation is empty: read it only after the hover or focus.
- The app's theme is pinned to light and the page always draws with `LIGHT`. Do not switch on
  `st.context.theme.type`: it follows the device and says `dark` on a phone in dark mode while the page stays light
  (light text on the light page, #316 follow-up). The `DARK` tokens stay for `page_html(dark=True)` only.
