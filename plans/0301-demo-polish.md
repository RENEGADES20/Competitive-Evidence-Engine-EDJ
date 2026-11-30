# 0301 - Demo mode: no demo tells, one combo question box, shorter answers

Issue: #301    Role: TL    Spec: specs/ui.md (Demo mode)    Design: none (follows `plans/0299-demo-mode.md`)

## Goal
With demo on, the Ask page looks exactly like live mode except the question box: a single "Question" combo box
(typeable + dropdown of the 30 questions). The only visible sign of demo mode is a small muted "Demo" toggle pinned
to the bottom-left corner of the window. Fixture answers are regenerated at about 150-220 words (hard cap 250).

## Files to change
- `src/cee/app/views/ask_page.py` - `demo_toggle()`: no `help`, no caption; rendered in a main-area
  `st.container(key="cee-demo")` (not `st.sidebar`, see step 1). `demo_page()`: live header + live caption, one
  `st.selectbox("Question", <30 texts>, index=None, accept_new_options=True)` (no ids shown), no "Prepared question"
  widget, live empty state; no match -> the live "No evidence" heading + `BEHAVIOR_HELP["refuse"]`.
- `src/cee/app/demo/replay.py` - drop `DEMO_CAPTION`; `NO_MATCH_TEXT` -> live refuse wording; status labels as live
  ("Building the answer", "How this answer was built: N steps in X s"); footer in the live shape (firms, cards, time;
  no "Demo mode", no Qn, no model/snapshot line).
- `src/cee/app/components.py` - `.st-key-cee-demo` CSS: fixed bottom-left, small, muted, above the sidebar.
- `scripts/build_demo_fixture.py` - prompt `demo-3` (length 150-220, cap 250, same structure, keeps the demo-2 rules);
  `word_count()` + reject over 250; stage texts in live wording: synthesize -> `REDUCE_RUNNING` ("Synthesizing the
  answer from the evidence matrix", was "Writing the answer from the evidence cards (prepared answer, no model call
  now)" x30), log -> "Saving the query" (was "Demo mode: nothing is saved" x30); a fixture word check runs before
  writing. `src/cee/app/demo/fixture.json` regenerated (Q1-Q30).
- `tests/test_demo_mode.py` - new/updated tests (Acceptance). `specs/ui.md` Demo mode section and the verify-list
  line "Demo mode (#299): ... prepared question set only ..." (L157), rewritten to the new behavior.
- `.claude/skills/verify-cee/features/ask-demo.md`, `scripts/verify_cee.py` (ask-demo step).
- `scripts/run_demo.ps1` / `.sh` header comments only if wording needs it.

## Steps
1. **Toggle.** Move it out of `st.sidebar` into a main-area keyed container (rendered before the demo/live branch)
   with CSS `.st-key-cee-demo{position:fixed;left:.75rem;bottom:.6rem;z-index:1000001;width:auto}`, small muted
   label, opacity .55 -> 1 on hover. Reason: a collapsed sidebar is moved off-screen with a transform, and a
   transformed ancestor becomes the containing block of a `position:fixed` child, so a toggle inside the sidebar
   would vanish with it. Check in the browser with the sidebar open and collapsed.
2. **Combo box.** Options = the 30 question texts; a picked option maps to its entry directly, new text goes through
   `replay.match()` (unchanged fuzzy match). Same label "Question", same place, live placeholder.
3. **Remove tells.** Neutralise every user-visible string in steps above; grep `src/cee/app` for
   `\b(demo|prepared|replay\w*)\b` in user-visible text (code identifiers and CSS keys may keep the names).
   Fixture: every `stages[*].text`, `plan_text` and `log` is scanned for the same pattern (builder + test).
   Q21's plan line "Decomposing the question (deepseek, one call)" is what live prints on the DeepSeek planner W12
   used (`src/cee/ask.py` L541, `plan.provider`), so it stays. Its sub-question a9 "... most prepared for the
   generational wealth transfer" is W12's planner output copied verbatim, not demo wording: the check allows a match
   only inside a sub-question string equal to the W12 report's plan, so builder-written wording cannot hide a tell.
4. **Builder.** `demo-3` prompt + 250-word reject; mock dry run of all 30 (fake client, 0 calls) first; then the
   real run (Paid calls); re-runs only for answers that fail review or the cap, prompt version recorded.
5. **Review.** Sonnet spot-check of all 30 (claims vs cards; Q18 must not generalise from one card). I read Q4, Q27,
   Q30, Q24, Q25, Q28, Q29 and >= 5 others.
6. **Tests, spec, recipe**, then verify-cee `ask-demo` + `ask-progress` (mock, snapshot `corpus-2026-11-19`).

## Acceptance
- [ ] AppTest, demo on, after a replay (pick a question, click Ask, then scan all page text incl. status trace, plan
  line, answer and footer) and after the no-match path (unrelated text, Ask, scan): no `\b(demo|prepared|replay\w*)\b` except the
  toggle label. Excluded as data: only fixture question texts and card passages (plus the W12 sub-question
  allowance of step 3).
- [ ] Test: no `\b(demo|prepared|replay\w*)\b` in any `stages[*].text`, `plan_text` or `log` of `fixture.json` (step 3 allowance).
- [ ] AppTest, demo on: no "Prepared question" widget; the one question widget is a selectbox labelled "Question"
  with `accept_new_options`; a listed option replays; new text (see gap 2) is matched or gets the live refuse text.
- [ ] Test: every `answer_md` <= 250 words; every `[n]` resolves; every number is in the cards; replay <= 5 s.
- [ ] Q4, Q27, Q30 traps and Q24, Q25, Q28, Q29 gap behavior kept (read by me, plus >= 5 others).
- [ ] Sonnet spot-check of all 30: no unsupported claim; Q18 fixed. Report in `.eval-runs/demo-fixture/review/`.
- [ ] verify-cee `ask-demo` PASS with screenshots: toggle bottom-left (sidebar open and collapsed), dropdown open,
  typed input matched, replay <= 5 s, full page with no demo wording. `ask-progress` PASS. `gh pr checks` green.

## Paid calls
Claude Opus `claude-opus-5-5` via the builder (`--provider anthropic`, `max_retries=0`): 1 call per question, Q1-Q30,
prompt `demo-3` = **30 calls**, plus at most **6 re-runs** (answers fixed after review or over the cap) -> total
<= 36. Why: the mock cannot write or judge narrative answers. A mock dry run of the whole builder comes first. Raw
request + response per call in `.eval-runs/demo-fixture/` (`raw/<qid>-demo-3.json`, `calls.jsonl`), tokens and cost
logged, reused never re-rolled. Sonnet spot-check runs as an agent (no API key). Approved by the user 2026-11-29.
Zero calls at demo time.

## Gaps found (read-only checks, 2026-11-29)
1. `.venv` Streamlit is 1.64.0; `st.selectbox` has `accept_new_options: bool = False`. OK.
2. AppTest's `Selectbox` has no notion of new options: `set_value("free text")` fails in `.index`
   (`options.index`). The AppTest covers the listed-option path and the widget's label/flag; typed new text is
   tested through the pick->entry helper + `match()` and in the browser (verify-cee).
3. Toggle must leave `st.sidebar` to stay visible when the sidebar is collapsed (step 1); confirm the main area
   has no transformed ancestor in 1.64 (browser check).
4. `?demo=1` shows in the address bar; the launch scripts use `CEE_DEMO=1`, so presenters should use them.
5. Fixture stage texts are tells in all 30 entries: synthesize "(prepared answer, no model call now)" and log "Demo
   mode: nothing is saved"; fixed in the builder and the fixture, checked by test. Entries have no `log` field today;
   the check covers it if one is added.
6. Q21 "most prepared" is in W12's real planner sub-question a9 (step 3 allowance); "deepseek" matches live.

## Progress log
- 2026-11-29 22:07 - plan written; branch `tl/301-demo-polish` from main 03ceca8; DB up to date (corpus-2026-11-19).
- 2026-11-29 22:10 - plan review CHANGES REQUESTED (issue comment 7268521964): synthesize stage fix, fixture word
  check, post-replay and no-match AppTest scans, narrower data exclusion, specs/ui.md L157, Q21 "deepseek" checked.
- 2026-11-29 22:12 - plan approved by the reviewer agent (round 2, issue comment 7268552024); notes: synthesize text in
  live's shape `f"{REDUCE_RUNNING} (deepseek, one call)"` (W12's provider, never anthropic); log times exact.
- 2026-11-29 22:33 - UI, builder checks, tests, recipe driver on mock: full pytest 1392 passed (mock fixture);
  builder mock dry run of 30 clean (0 calls); verify-cee ask-demo on the mock fixture PASS for toggle (sidebar open and
  collapsed), combo box, replay 4.3-4.5 s, full-page word scan, no-match; ask-progress PASS.
- 2026-11-29 22:35 - real run `demo-3`: 30 Opus calls, $1.85 (raw: `.eval-runs/demo-fixture/raw/*-demo-3.json`).
  Citations, numbers and tell words all pass, but 25/30 answers are over the 250-word cap (239-308, mean 266; was
  294-406, mean 358), so the builder rejected the build (`fixture-rejected-demo-3.json`). Fixing 25 needs more than
  the 6 planned re-runs: stopped and asked for approval of a stricter `demo-4` re-run of the 25.
