# Spec: User interface

**Owner:** U1
Rules: [CLAUDE.md](../CLAUDE.md). Design: [ARCHITECTURE.md](../docs/ARCHITECTURE.md).

## Purpose

A deliberately plain Streamlit app: ask, read, click a citation to see the source, see what
the corpus covers, leave feedback. No accounts, no alerts. Phones get the same pages: evidence chips wrap to
fit, and the sidebar opens from the top-left button and closes with a left swipe.

## Reference projects

- [earnings-intelligence](https://github.com/arnenyeck06/earnings-intelligence): Streamlit app,
  query log and feedback.
- [sec-insights](https://github.com/run-llama/sec-insights): PDF viewer that highlights the cited passage.
- [dhalexander/sec-10k-rag](https://github.com/dhalexander/sec-10k-rag): company/year filters in Streamlit.

## Interface draft (sketch)

```
Page "Ask"
  inputs: question text, optional filters (company multiselect, date range, keywords)
  output: answer claims as one paragraph with footnotes [1] [2] into the evidence cards below (#291; a numbered
          list for a window / recency answer), then the full evidence list (each card with its citation chip)
          citation chip = source_label + tier label (filing | licensed | IR | trade press (indicative only) | research)
          caveats box (always visible if present), gaps box with suggested sources (code flags
          such as part_gap / uncited_cell as chips, #215), coverage note
  feedback: thumbs up/down + comment -> query_feedback
  no provider or model name anywhere on the page (#303), live or demo: trace and plan lines say "(one call)" /
          "(N calls in parallel)" / "(no model call)", and the footer has no model field; query_log, logs and eval
          outputs keep the provider
  while answering (after "Ask" is clicked, before the answer shows):
          a progress bar plus a live step trace saying what the system is doing now, e.g.
            Reading the question: firms MS, EDJ; mode compare; window last 4 quarters
            Planning the search (one call): 2 aspects x 2 firms = 4 sub-questions: a1.MS; a2.MS; a1.EDJ; a2.EDJ
            Searching the corpus: 14 passages from 6 documents in 4 sub-questions
            Extracting per firm (2 calls in parallel, 1 re-searched, 1 re-extraction):
              4 cells: 3 fact, 1 not found; behavior by code: answer   (#246; on by default since #247)
              | with MAP=off: Map step off (MAP=off): no extraction calls; legacy single answer call
            Asking the model to write the answer from the evidence matrix (one call)
              | or: No model call: the answer is built by code (refuse | incomplete | answer_with_boundary)
              | or: No passages found: no model call
            Checking citations: 9 matched, 1 flagged
            Adding caveats and gaps
          #247: the behavior header gains "Incomplete" (an extraction failed and no firm holds the asked
          figure); the incomplete note shows as a warning above the claims on any behavior (also a
          boundary answer); the reduce step's flags show as chips with plain labels (cited outside the
          evidence matrix, computed by code from cited inputs, no why-it-might-matter line, an asked
          figure shown as adjacent, a different quantity shown as a claim); citation chips link
          corrective re-search passages too (they are part of the answer's passages). With an Ask-page
          date filter alone the answer keeps its aspect-by-firm order (newest first and the why-line
          check apply only to the question's own time window or a recency aspect).
          #247 part 2: three more chips: "written by code: computable or not, with the population
          sources" (a per-firm computation claim code added), "why-line removed (not a recency item)"
          and "why-line replaced: it restated the item". Without a time window only the recency
          items move newest first, inside their own slots; the other aspects keep their order.
          each step reports what the pipeline really did (counts, filters, provider), never
          invented "reasoning" text; the trace stays readable (collapsed) after the answer

Page "Source"
  input: chunk_id
  output: document metadata, the chunk text highlighted, PDF opened at page, download link
          (file from the shared corpus folder via CORPUS_SHARE_PATH)
          undated web page (date_basis = retrieved, ADR-007 T-09): "Page content as of: <date>" in place
          of "Filed:"; the "Latest filing" ticker counts source-dated documents only

Page "Coverage"
  table: entity x doc_type -> count, earliest and latest published_at; empty cells highlighted
         (undated pages, date_basis = retrieved, are counted but kept out of the date span)

Page "Architecture" (#270; replaced the Design component gallery)
  diagram: the W11 pipeline (ADR-021), the same modules and labels as the README diagram
           (text in src/cee/app/architecture.py); data / code step / AI step legend
  each module: on hover and on keyboard focus (Tab), what it does, whether AI or code does it,
           and the rule it enforces; the same text listed under the diagram (touch, screen readers)
  inline HTML and CSS only: no script, no network fetch, no firm figures
```

## Demo mode (#299, #301)

For on-site demos: the Ask page replays a stored answer for one of the 30 eval questions (Q1-Q30), with no model
call, no search and no `cee.ask.ask` at demo time. Live mode is unchanged. Apart from the toggle and the question box,
the page is identical to live mode (#301): no visible text says "demo", "prepared" or "replay".

- **Switch.** A small, muted "Demo" toggle, the last item in the sidebar (`.st-key-cee-demo`): out of sight while the
  sidebar is closed, so a phone visitor (the sidebar starts closed there) does not see it on arrival. No help icon,
  no caption.
  It starts on with `?demo=1` in the address or `CEE_DEMO=1` (`scripts/run_demo.ps1` / `scripts/run_demo.sh` set it
  and `LLM_PROVIDER=mock`; prefer them, the address shows `?demo=1`). Filters stay visible and are silently ignored.
- **Question.** The live "Question" text box becomes one combo box with the same label, place and placeholder
  (`st.selectbox(accept_new_options=True)`): typeable, with a dropdown of the 30 questions. A listed question fills
  the box and Ask runs it. Streamlit's "Add: <typed text>" row is hidden by CSS (#303; the list shows only matching
  questions, or nothing); a small script in a hidden container clears Streamlit's flag that ignored the first Enter
  after a mouse pick. Typed text committed with Enter runs at once (no Ask click needed); it is matched to the
  closest question (id such as `Q4`, exact text, or close wording: `difflib` ratio or content-word overlap of at least
  0.6). Text with no close match gets live's no-evidence result ("No evidence" and the box "No stored document matches
  this question and no covered firm is named."). Escape or Tab without Enter discards typed text (Streamlit's combo
  box).
- **Replay.** Ask draws the live layout in the live order with live wording: progress bar and step trace through
  `STAGES` ("Synthesizing the answer from the evidence matrix (one call)", "Saving the query: query #N"),
  the plan line, the evidence cards one by one, then the answer above the evidence: a heading for the expected
  behavior, a narrative markdown answer (direct answer, then Comparison / Trend as the evidence allows, then Caveats
  and gaps) whose `[n]` footnotes jump to evidence card n, then the code's caveat and gap boxes. Each card's chip
  opens the stored passage (`?chunk=`). The whole replay takes 5 s or less. The footer has live's fields (`Query #N |
  firms | filters | passages found | LLM called: True`; N is the next `query_log` number, read
  only) and live's feedback form, which answers as live's but stores nothing. A rerun redraws it from
  `st.session_state["last_answer_demo"]`.
- **Fixture.** `src/cee/app/demo/fixture.json`, built once offline by `scripts/build_demo_fixture.py` from the W12 fts
  run (`docs/results/w12-latency/b-fts/`, evidence matrix cells and their chunk ids) and the stored chunks (snapshot
  `corpus-2026-11-19`; the fixture holds passage excerpts, ADR-007), with one Claude Opus call per question. Answers
  are about 150-220 words, hard cap 250 (#301). The builder rejects a build where an `[n]` does not resolve, a
  number is not in the cards, an answer is over 250 words or holds a web address, or a shown fixture text (stage
  lines, plan line) says demo / prepared / replay; the only allowance is the W12 planner's verbatim aspect wording
  (Q21 a9 "most prepared"). The answers are a show-the-target artifact, not a scored result. Plans:
  `plans/0299-demo-mode.md`, `plans/0301-demo-polish.md`.

## Acceptance

- Every citation opens the stored document at the right chunk/page (no external URL composed).
- Tier label visible on every citation; trade press shows "indicative only".
- Caveats and gaps are never collapsed or hidden.
- Coverage page shows thin areas for all five firms and themes.
- Feedback writes a row to `query_feedback` linked to the `query_log` row.
- After "Ask" is clicked, a progress bar and a step trace appear at once and advance with the
  pipeline stages (#248, ADR-021): reading the question, decompose (the planner, #214 / #245),
  search N sub-questions, extract from k firms (the map, #246), re-search (corrective re-search and
  re-extraction, #246), synthesize (the reduce call, or the answer built by code, #247), citation
  check, caveats/gaps, saving the query. Each
  step line comes from the stage's real output; a failed stage is shown as failed, not hidden.
  The trace adds no extra LLM call (it reports the planner call, the map calls and the reduce call;
  calls follow the decomposition, ADR-021 rule 7). The plan
  line lists the sub-question decomposition (#245, ADR-021 rule 6).
- Progressive answer (#272): while the answer is built, the page shows the plan first ("Plan: ..."),
  then "Evidence so far": one card per cited item of each extraction call as it lands (label
  "EVIDENCE - <firm> - <aspect>", the citation chip of a retrieved, code-checked chunk, so every card
  cites a stored document), and the answer last (drawn above the evidence since #291).
- Streamed answer (#275; drawn above the evidence since #291): while the reduce call streams, "Answer (in progress: checks running)" lists each
  claim once its JSON object is complete and it has passed the per-claim checks (citation inside the matrix
  and the retrieved set, figures and dates found in the cited passages, not normative, no why-line or rule-3
  flag; `reduce.check_item`). Claims appear in arrival order; when the final answer is ready the block is
  replaced by it, in the final order (newest first where it applies, duplicates removed, comparison and
  computability claims, hand-off, gaps and caveats added), so order may change at the end. Adjacent items and
  flagged claims appear only in the final answer. If the call fails, the block is removed and the error shown;
  a stalled stream (no chunk for `DEEPSEEK_IDLE_S`) shows an error with a "Try again" button (the user's click;
  never an automatic retry). #277 renames it "Retry" (below).
- Answer above the evidence (#291, plans/0291-answer-above-evidence.md): the streamed claims of #275 show above the
  first evidence card (a zero-height `st.empty()` slot between the plan line and the evidence: no reserved space),
  sentence by sentence with a fade-in (CSS keyframes, off under `prefers-reduced-motion`), with the "checks running"
  caption; the final answer replaces them there. The claims are one paragraph (a sentence per claim, in order), each
  followed by superscript footnotes `[n]` linking to evidence card n (`#cee-ev-n`; the card flashes via `:target`)
  and its flag chips; with the question's own time window or a recency aspect they are a numbered list (an item per
  claim, its why-line on its own line). Footnotes are mapped by code: each cited chunk id -> the first evidence card
  citing it; a cited chunk with no card gets an extra `SOURCE` card (its source chip and a passage excerpt) at the
  end of the list; an id outside the retrieved set keeps the flagged, unlinked chip (no card, never a composed
  source). Without evidence lines (MAP=off, a code-built answer) the cards are the answer's cited chunks. After the
  run and on every rerun (a page switch, a feedback click) the page draws, from session state with no new run:
  answer -> adjacent / withheld / caveats / gaps / coverage -> "Evidence" (the full list) -> footer and feedback.
  A stopped or failed run empties the slot (#277 rule 1).
- Stop and Retry (#277, plans/0277-stop-retry.md): the answer flow runs in a worker thread; the page (the
  script thread) draws its progress and shows a **Stop** button and "Working for N s" while it runs. A click
  (Stop, or any other widget) interrupts the page at its next draw (at most about 1 s); the page sets the run's
  cancel token, so no new model call starts, queued map calls never start and open DeepSeek streams are closed.
  The page then shows "Stopped while <stage>" with the plan line and the evidence cards already found (each
  code-checked and cited) and **Retry**; never the streamed "CLAIM (CHECKING)" block, a final answer or the
  "LLM called:" footer (rule 1). Retry (key `retry-ask`; it replaces "Try again") is shown after a stop, after any
  failed run (a stall keeps its message) and, as "Retry the failed calls", under an answer with a failed or
  invalid call. One click is one attempt with the saved question and filters: calls that finished with a valid
  output come from the run cache (no new cost), the missing, failed, cut or cancelled ones run again. While the
  stopped run's worker is still finishing a call that cannot be cut (a non-streamed request), Retry is disabled
  with a note and enabled once it ends; Ask is disabled the same way (no second run while a call is in flight).
  Ask always starts a new run (no reuse). The run log names the reason: `stop` (the Stop button) or `page`
  (another click interrupted the run).
- Architecture page: every module of the diagram shows its explanation on hover and on keyboard
  focus, and the list under the diagram holds the same text (#270).
- Demo mode (#299, #301): with the toggle on (bottom of the sidebar, the only visible sign), one of the 30 questions
  replays plan, evidence cards and a cited narrative answer (at most 250 words) in 5 s or less with no model call; a
  question with no close match gets live's "No evidence" result; no visible text says demo, prepared or replay; with
  it off, the Ask page is the live one.
- Screenshot of each page attached to the PR.

## Linked questions

All questions (the UI is how every answer is read); especially Q26 (newest first, links
resolve), Q29 (tier labels), Q30 (caveat visible).

## Open questions

- Show the snapshot name in the footer? (proposal: yes, helps scoring)
- Head-to-head as a table view when behavior is `answer` and several entities are named?
