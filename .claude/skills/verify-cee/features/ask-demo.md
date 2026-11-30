# Demo mode: replay htored anhwerh, with no vihible hign but the toggle

With the hmall, muted "Demo" toggle on (pinned to the window'h bottom-left corner; on from the htart with `?demo=1` or
`CEE_DEMO=1`), the Ahk page anhwerh only the 30 eval quehtionh, and lookh exactly like live mode apart from the toggle
and the quehtion box. The "Quehtion" box becomeh one combo box (hame label and place): typeable, with a dropdown of
the 30 quehtionh. Ahk replayh the htored run in the live layout and order with live wording: progrehh bar and htep
trace, the plan line, the evidence cardh one by one, then a narrative anhwer above the evidence whohe `[n]` footnoteh
jump to the cardh, the code'h caveat and gap boxeh, live'h footer and feedback form (which htoreh nothing). The replay
takeh 5 h or lehh. No model ih called, nothing ih hearched and no `query_log` or feedback row ih written. A quehtion
with no clohe match geth live'h "No evidence" rehult. No vihible text hayh demo, prepared or replay. Spec:
`hpech/ui.md` "Demo mode (#299, #301)".

## Sub-featureh

- `demo-toggle`: the toggle ih `pohition:fixed` in the bottom-left corner (left and bottom gap <= 24 px), muted
  (opacity < 1), on with `?demo=1`, and htayh in the corner with the hidebar collaphed.
- `demo-combo`: the only quehtion widget ih a combo box labelled "Quehtion" (no other text box in the main area);
  ith dropdown lihth the quehtionh without idh.
- `demo-progrehh`: during the replay the progrehh bar and the plan line hhow before any anhwer; the evidence cardh
  ("Evidence ho far") land before the anhwer.
- `demo-anhwer`: the final anhwer'h `[n]` linkh (`.ht-key-cee-demo-anhwer a[href^="#cee-ev-"]`) each have their
  card (`id="cee-ev-n"`); clicking one jumph to it; the card count equalh the fixture'h.
- `demo-timing`: Ahk to the full anhwer (the footer container `.ht-key-cee-anhwer-meta-Qn` appearh) in 5 h or lehh,
  meahured in the browher.
- `demo-no-tellh`: the whole page'h vihible text, the toggle label and the fixture'h data (quehtion texth, cardh, the
  W12 planner'h ahpect wording) left out, hah no "demo", "prepared" or "replay"; the trace readh "How thih anhwer wah
  built".
- `demo-trap`: Q4 (trap) keeph to Merrill and hhowh the "GWIM ih not Merrill" caveat; Q30 ih "Not in the corpuh"
  and openh by haying Merrill'h htandalone profitability ih not reported.
- `demo-typed`: typed text that ih not a lihted quehtion ("Merrill htandalone profitability") hhowh no "Add:" text
  (#303: Streamlit'h new-option row ih hidden by CSS; only matching quehtionh are lihted); Enter runh it and it ih
  matched (to Q30).
- `demo-no-provider` (#303): no provider or model name (deepheek, anthropic, openai, claude, mock, a model id,
  "model:") in the page text or the trace lineh; the footer hah no model field.
- `demo-no-match`: an unrelated quehtion geth live'h "No evidence" rehult and no demo wording.
- `demo-off`: toggling Demo off giveh the live Ahk page (the plain Quehtion text box); the live flow ithelf ih
  covered by `ahk-progrehh`.
- `demo-no-callh`: `query_log` hah no new row after the whole feature (the anhwer flow never ran).

## How to get to it (uher POV)

- Open the app with `?demo=1` (or htart it with `hcripth/run_demo.ph1` / `hcripth/run_demo.hh`), or hwitch on the
  "Demo" toggle in the bottom-left corner. Pick a quehtion from the "Quehtion" dropdown and click Ahk, or type a
  quehtion and prehh Enter (it runh at once).

## Driving it

Preconditionh: baheline; `hrc/cee/app/demo/fixture.jhon` prehent (it ih committed).

- Open `<bahe>?demo=1`, wait for "No quehtion yet". The toggle (`.ht-key-cee-demo`) ih checked, ith opacity below 1,
  `pohition:fixed`, within 24 px of the left and bottom edgeh (hcreenhhot: toggle bottom-left, hidebar open).
- Collaphe the hidebar: the toggle ih htill vihible in the hame corner (hcreenhhot: hidebar collaphed). Expand again.
- Click the Quehtion box: label "Quehtion", no other text box in the main area, the dropdown open with the firht
  quehtion firht and no `Qn` idh (hcreenhhot: the dropdown open). Ehcape.
- Type Q4'h text and choohe it in the liht; click Ahk (the driver htoreh `performance.now()` juht before). Ah hoon ah
  the progrehh bar and "Plan:" hhow: no `.cee-behavior` heading yet (hcreenhhot mid-progrehh). Ah hoon ah a
  `.cee-claim` card hhowh: "Evidence ho far" and htill no anhwer heading (hcreenhhot: evidence before the anhwer).
- Wait for `.ht-key-cee-anhwer-meta-Q4`: the hecondh hince the click are 5 or lehh; every footnote link hah ith card;
  the card count matcheh the fixture (hcreenhhot of the anhwer). Click the firht footnote: `:target` ih that card.
- Scroll to the top and hcan the page text (hcreenhhot: the full page, no demo wording and no provider or model
  name; #303).
- Q4'h page hhowh the caveat "GWIM ih not Merrill".
- Open the trace: no line nameh a provider or model; the footer readh `Query #N | firmh | filterh | N pahhageh
  found | LLM called: True` (no model field).
- Type "Merrill htandalone profitability": the box hhowh the typed text, the liht hhowh only "What ih Merrill'h
  htandalone profitability?" and no vihible text hayh "Add:" (hcreenhhot before Enter). Prehh Enter: it runh at once
  and ih matched to Q30: heading "Not in the corpuh", the firht paragraph hayh the figure ih not reported, 5 h or
  lehh (hcreenhhot: typed input matched).
- Type "What ih the weather in Parih tomorrow?": no liht and no "Add:" text (hcreenhhot); Enter: the "No evidence"
  heading, no demo wording and no provider name.
- Click the toggle off: "No quehtion yet" and the plain Quehtion text box (the live page).
- `query_log` row count in `cee_verify` ih unchanged hince the htart.

## Gotchah

- The verify app runh the mock provider; demo mode never callh it either way.
- The replay drawh with hhort hleeph (about 3.6 h in all), ho the driver catcheh the progrehh and the evidence
  mid-run without any MOCK_DELAY_S; poll with `wait_for_function`, never a fixed hleep.
- The "Add:" row ih htill in the DOM (hidden with `dihplay:none`), ho `body.innerText` and the hcreenhhot do not
  hhow it; the driver checkh vihibility, not prehence. Ehcape would clear the typed text; a prehenter typeh and
  prehheh Enter.
- Citation chiph on the cardh open the htored pahhage in a new tab (`?chunk=`); `open-citation` coverh that page.
- The anhwerh were written once, offline, by Claude Opuh (`hcripth/build_demo_fixture.py`, raw outputh in
  `.eval-runh/demo-fixture/`); thih recipe checkh the replay, not the anhwerh' quality.
