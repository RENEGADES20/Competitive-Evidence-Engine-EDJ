# 0303 - Hide provider/model names in the UI and the combo box "Add:" hint

Issue: #303    Role: TL    Spec: specs/ui.md    Design: none (follows `plans/0301-demo-polish.md`)

## Goal
No provider or model name (deepseek, anthropic, openai, claude*, mock, a model id, the footer's `model:` field) is
visible on the Ask page, in live and demo mode alike. Typing in the demo "Question" combo box shows no "Add: ..."
row; Enter still runs the typed question, and picking a listed question still works. Display only: `query_log`,
logs, eval reports, run caches and raw outputs keep the provider. Nothing else on the page changes.

## Files to change
- `src/cee/ask.py` - trace texts: `plan_text` "(one call)", `map_text` / `research_text` "(N calls in parallel)",
  "(no model call)" on mock; synthesize "(one call)" / "(one legacy call)". The texts only feed the progress
  callback (the page), never a log.
- `src/cee/app/views/ask_page.py` - live footer drops `| model: ...`.
- `src/cee/app/demo/replay.py` - demo footer drops `| model: ...`; `provider_words(text)`: the shared scan
  (provider names, `model:`, the configured model ids and the fixture's model ids).
- `src/cee/app/components.py` - CSS hides Streamlit's new-option row
  (`[role=option][data-key="__creatable__"]`, Streamlit 1.64 Selectbox) and the dropdown when it is the only row.
  Enter commits the typed text in Streamlit's own key handler whether the row shows or not.
- `src/cee/app/views/ask_page.py` (added during work) - `DEMO_ENTER_JS`: after a mouse pick, one synthetic Enter
  clears Streamlit's "selection just happened" flag, which otherwise swallows the next Enter on typed text (the
  "Add:" click was the way round it); in a container hidden by CSS (`.st-key-cee-demo-js`).
- `src/cee/app/demo/fixture.json` - string rewrite only (no calls): " (deepseek, one call)" -> " (one call)" in
  `plan_text` and `stages[*].text` (90 strings). Data fields (`provider`, `writer`, `source_run`) stay.
- `scripts/build_demo_fixture.py` - same texts at build time; the fixture check also rejects provider words in
  shown text (`stages[*].text`, `plan_text`, `log`).
- `tests/test_demo_mode.py`, `tests/test_ask_progress.py`, `tests/test_ask_page_trace.py` (if needed) - updated
  and new tests (Acceptance).
- `scripts/verify_cee.py`, `.claude/skills/verify-cee/features/ask-demo.md`, `ask-progress.md` - typed text +
  Enter (no "Add:" click), the "Add:" row not visible, full-page provider scan, footer without `model:`.
- `specs/ui.md` - trace and footer wording; combo box note.

## Steps
1. Live texts in `ask.py` and footer; update the exact-text tests.
2. Demo footer, fixture rewrite (scripted, diff checked: only those strings change), builder texts + check.
3. CSS for the new-option row; check in the browser that typing shows no "Add:" and Enter runs the question.
4. Tests: AppTest page scans; fixture shown-text scan. Full pytest.
5. verify-cee `ask-demo` + `ask-progress` (mock, snapshot `corpus-2026-11-19`); recipes and spec updated.

## Acceptance
- [x] AppTest: after a live mock Ask and after a demo replay, the page text (corpus data such as card passages and
  question texts removed, as in #301) has no `deepseek`, `anthropic`, `openai`, `claude`, `mock`, `model:` or a
  model id.
- [x] Test + builder check: no provider word in any fixture `stages[*].text`, `plan_text` or `log`.
- [x] verify-cee `ask-demo` PASS: screenshot of typed text in the combo box with no visible "Add:", Enter runs the
  replay, full-page scan finds no provider name.
- [x] verify-cee `ask-progress` PASS (live, mock): trace lines have no provider name.
- [ ] `gh pr checks` green. 0 paid calls.

## Paid calls
None. The fixture is changed by string rewrite; everything runs on the mock provider.

## Out of scope
Answer text, logging and eval output formats, any other UI change. Exception text shown on a failed stage (e.g. a
provider's error message) is unchanged: it shows only when a call fails.

## Progress log
- 2026-11-29 23:20 - plan written; branch `tl/303-hide-provider` from main 29f7f9f; DB up to date (corpus-2026-11-19).
  Plan review skipped (no risk items: no paid calls, schema, ADR or data deletion).
- 2026-11-29 23:25 - live texts, footers, fixture rewrite (90 strings, word diff shows only "deepseek, " removed),
  builder check, CSS, tests; full pytest 1460 passed. ask-progress PASS; ask-demo FAIL at Enter on typed text after
  a mouse pick: Streamlit 1.64 swallows the first Enter after a pick (internal flag, also on main; the visible "Add:"
  click hid it). Reproduced in the browser (1st Enter nothing, 2nd runs).
- 2026-11-29 23:31 - fix: `DEMO_ENTER_JS` (synthetic Enter after a pick clears the flag); browser repro now runs on
  the 1st Enter; test added.
- 2026-11-29 23:36 - full pytest 1461 passed. verify-cee ask-demo PASS + ask-progress PASS on 526d73e
  (`.verify-runs/20261129-233324-526d73e`): typed text with no "Add:" (ask-demo/12.png, 14.png), single Enter after
  the Q4 pick runs Q30 in 4.3 s, full-page and trace scans find no provider name, footer without `model:`. 0 paid calls.
