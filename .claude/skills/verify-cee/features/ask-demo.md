# Demo mode: replay stored answers, with no visible sign but the toggle

With the small, muted "Demo" toggle on (the last item in the sidebar, out of sight while the sidebar is closed; on
from the start with `?demo=1` or
`CEE_DEMO=1`), the Ask page answers only the 30 eval questions, and looks exactly like live mode apart from the toggle
and the question box. The "Question" box becomes one combo box (same label and place): typeable, with a dropdown of
the 30 questions. Ask replays the stored run in the live layout and order with live wording: progress bar and step
trace, the plan line, the evidence cards one by one, then a narrative answer above the evidence whose `[n]` footnotes
jump to the cards, the code's caveat and gap boxes, live's footer and feedback form (which stores nothing). The replay
takes 5 s or less. No model is called, nothing is searched and no `query_log` or feedback row is written. A question
with no close match gets live's "No evidence" result. No visible text says demo, prepared or replay. Spec:
`specs/ui.md` "Demo mode (#299, #301)".

## Sub-features

- `demo-toggle`: the toggle is in the sidebar with no sidebar widget below it, muted (opacity < 1), on with
  `?demo=1`, and off screen with the sidebar collapsed.
- `phone-sidebar`: at 390x844 the sidebar starts closed (toggle not on screen); the top-left button opens it; a left
  swipe on it closes it (`components.SWIPE_JS`).
- `phone-evidence`: at 390x844 no evidence chip's source id is squeezed (at least 100 px wide, at most 2 lines: a
  long id such as `MER-PR-web-advisor-development-program#0` breaks once at a hyphen) and the chip stays inside its
  card (the tier label may wrap under the id).
- `demo-combo`: the only question widget is a combo box labelled "Question" (no other text box in the main area);
  its dropdown lists the questions without ids.
- `demo-progress`: during the replay the progress bar and the plan line show before any answer; the evidence cards
  ("Evidence so far") land before the answer.
- `demo-answer`: the final answer's `[n]` links (`.st-key-cee-demo-answer a[href^="#cee-ev-"]`) each have their
  card (`id="cee-ev-n"`); clicking one jumps to it; the card count equals the fixture's.
- `demo-timing`: Ask to the full answer (the footer container `.st-key-cee-answer-meta-Qn` appears) in 5 s or less,
  measured in the browser.
- `demo-no-tells`: the whole page's visible text, the toggle label and the fixture's data (question texts, cards, the
  W12 planner's aspect wording) left out, has no "demo", "prepared" or "replay"; the trace reads "How this answer was
  built".
- `demo-trap`: Q4 (trap) keeps to Merrill and shows the "GWIM is not Merrill" caveat; Q30 is "Not in the corpus"
  and opens by saying Merrill's standalone profitability is not reported.
- `demo-typed`: typed text that is not a listed question ("Merrill standalone profitability") shows no "Add:" text
  (#303: Streamlit's new-option row is hidden by CSS; only matching questions are listed); Enter runs it and it is
  matched (to Q30).
- `demo-no-provider` (#303): no provider or model name (deepseek, anthropic, openai, claude, mock, a model id,
  "model:") in the page text or the trace lines; the footer has no model field.
- `demo-no-match`: an unrelated question gets live's "No evidence" result and no demo wording.
- `demo-off`: toggling Demo off gives the live Ask page (the plain Question text box); the live flow itself is
  covered by `ask-progress`.
- `demo-no-calls`: `query_log` has no new row after the whole feature (the answer flow never ran).

## How to get to it (user POV)

- Open the app with `?demo=1` (or start it with `scripts/run_demo.ps1` / `scripts/run_demo.sh`), or switch on the
  "Demo" toggle at the bottom of the sidebar (open it from the top-left button on a phone). Pick a question from the "Question" dropdown and click Ask, or type a
  question and press Enter (it runs at once).

## Driving it

Preconditions: baseline; `src/cee/app/demo/fixture.json` present (it is committed).

- Open `<base>?demo=1`, wait for "No question yet". The toggle (`.st-key-cee-demo`) is checked, its opacity below 1,
  inside the sidebar with no other sidebar widget below it (screenshot: sidebar open, toggle at its bottom).
- Collapse the sidebar: the toggle is off screen (screenshot: sidebar collapsed).
- Phone size 390x844, reload `?demo=1`: the sidebar is closed and the toggle off screen; click the top-left button:
  the toggle shows; dispatch a left swipe (touchstart at x=250, touchend at x=120) on the sidebar: it closes
  (screenshot). Back to the default size, sidebar open.
- Click the Question box: label "Question", no other text box in the main area, the dropdown open with the first
  question first and no `Qn` ids (screenshot: the dropdown open). Escape.
- Type Q4's text and choose it in the list; click Ask (the driver stores `performance.now()` just before). As soon as
  the progress bar and "Plan:" show: no `.cee-behavior` heading yet (screenshot mid-progress). As soon as a
  `.cee-claim` card shows: "Evidence so far" and still no answer heading (screenshot: evidence before the answer).
- Wait for `.st-key-cee-answer-meta-Q4`: the seconds since the click are 5 or less; every footnote link has its card;
  the card count matches the fixture (screenshot of the answer). Click the first footnote: `:target` is that card.
- Scroll to the top and scan the page text (screenshot: the full page, no demo wording and no provider or model
  name; #303).
- Phone size 390x844: every `.cee-claim .cee-chip` id is at least 100 px wide and at most 2 lines high, and the
  chip's right edge is inside its card (screenshot). Back to the default size.
- Q4's page shows the caveat "GWIM is not Merrill".
- Open the trace: no line names a provider or model; the footer reads `Query #N | firms | filters | N passages
  found | LLM called: True` (no model field).
- Type "Merrill standalone profitability": the box shows the typed text, the list shows only "What is Merrill's
  standalone profitability?" and no visible text says "Add:" (screenshot before Enter). Press Enter: it runs at once
  and is matched to Q30: heading "Not in the corpus", the first paragraph says the figure is not reported, 5 s or
  less (screenshot: typed input matched).
- Type "What is the weather in Paris tomorrow?": no list and no "Add:" text (screenshot); Enter: the "No evidence"
  heading, no demo wording and no provider name.
- Click the toggle off: "No question yet" and the plain Question text box (the live page).
- `query_log` row count in `cee_verify` is unchanged since the start.

## Gotchas

- The verify app runs the mock provider; demo mode never calls it either way.
- The replay draws with short sleeps (about 3.6 s in all), so the driver catches the progress and the evidence
  mid-run without any MOCK_DELAY_S; poll with `wait_for_function`, never a fixed sleep.
- The "Add:" row is still in the DOM (hidden with `display:none`), so `body.innerText` and the screenshot do not
  show it; the driver checks visibility, not presence. Streamlit 1.64 ignores the first Enter after a mouse pick (an
  internal flag); `ask_page.DEMO_ENTER_JS` clears it after each pick, and the driver's single Enter after the Q4 pick
  proves it. Escape would clear the typed text; a presenter types and
  presses Enter.
- Citation chips on the cards open the stored passage in a new tab (`?chunk=`); `open-citation` covers that page.
- The answers were written once, offline, by Claude Opus (`scripts/build_demo_fixture.py`, raw outputs in
  `.eval-runs/demo-fixture/`); this recipe checks the replay, not the answers' quality.
