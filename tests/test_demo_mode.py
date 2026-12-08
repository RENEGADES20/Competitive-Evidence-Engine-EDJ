"""Demo mode (#299): the prepared fixture, fuzzy matching, and the Ask page replay (no call to cee.ask.ask)."""
import html
import time

import pytest
from streamlit.testing.v1 import AppTest

from cee.app.demo import replay as R

FX = R.load_fixture()
STATS = {"snapshot": "corpus-2026-11-19", "firms": 5, "docs": 10, "chunks": 100, "latest": "2026-11-01"}


# ---------- the fixture ----------

def test_fixture_has_the_30_questions():
    assert [e["id"] for e in FX["questions"]] == [f"Q{i}" for i in range(1, 31)]
    assert FX["snapshot"] == "corpus-2026-11-19"


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_every_citation_resolves_to_a_card(entry):
    assert entry["cards"], "every prepared answer has evidence cards"
    assert R.cited_numbers(entry["answer_md"]), "the answer cites its cards"
    assert R.bad_citations(entry) == []


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_every_number_in_the_answer_is_in_the_cards(entry):
    assert R.unmatched_numbers(entry) == []


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_replay_takes_five_seconds_or_less(entry):
    from cee.ask import STAGES
    assert [s["stage"] for s in entry["stages"]] == list(STAGES)
    assert sum(s["seconds"] for s in entry["stages"]) <= R.MAX_REPLAY_S


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_answer_is_at_most_250_words(entry):
    assert R.word_count(entry["answer_md"]) <= R.MAX_WORDS == 250


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_no_tell_words_in_the_fixture_text_the_page_shows(entry):
    """#301: every stage's trace text, the plan line and a log text; the answer too. The only data allowed to hold
    such a word is the W12 planner's verbatim aspect wording (Q21 a9 "most prepared") and the question itself."""
    assert R.fixture_tells(entry) == []
    assert R.tells(entry["answer_md"], [entry["text"]]) == []


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_no_provider_or_model_name_in_the_fixture_text_the_page_shows(entry):
    """#303: no deepseek / anthropic / openai / claude / mock / model id in the trace texts, plan line or log."""
    assert R.fixture_provider_words(entry) == []
    assert R.provider_words(entry["plan_text"]) == [] and "(one call)" in entry["plan_text"]


def test_provider_scan_finds_names_and_ids():
    assert R.provider_words("Decomposing the question (deepseek, one call)") == ["deepseek"]
    assert R.provider_words("x | model: mock | y") == ["model:", "mock"]
    assert R.provider_words("OpenAI, Anthropic and claude-opus-5-5") == ["OpenAI", "Anthropic", "claude-opus-5-5"]
    assert R.provider_words("uses deepseek-v4-pro", ids={"deepseek-v4-pro"}) == ["deepseek-v4-pro", "deepseek-v4-pro"]
    assert R.provider_words("the business model and a modelling note") == []
    assert R.provider_words("Morgan Stanley works with OpenAI", ["Morgan Stanley works with OpenAI"]) == []
    assert R.fixture_provider_words({"stages": [{"text": "Synthesizing (deepseek, one call)"}]}) == ["deepseek"]
    assert {"claude-opus-5-5", "deepseek-v4-pro"} <= R.model_ids(FX)


def test_aspect_allowance_is_the_w12_wording_only():
    q21 = next(e for e in FX["questions"] if e["id"] == "Q21")
    assert any(R.TELL_RE.search(a) for a in q21["aspects"])   # the one real case the allowance exists for
    assert all(a in q21["plan_text"] for a in q21["aspects"])
    assert R.fixture_tells({**q21, "log": "Demo mode: nothing is saved"}) == ["Demo"]
    assert R.tells("Replayed in 2 s; prepared answer") == ["Replayed", "prepared"]
    assert R.tells("demographic trends; it demonstrates") == []


@pytest.mark.parametrize("entry", FX["questions"], ids=lambda e: e["id"])
def test_no_web_address_in_an_answer(entry):
    assert not R.URL_RE.search(entry["answer_md"])   # citations are [n] cards, never URLs (ground rule 2)


def test_strip_links_keeps_the_text():
    assert R.strip_links("[InvestmentNews](https://x.example/a) reported it [2].") == "InvestmentNews reported it [2]."


def test_word_count_leaves_out_citations_and_marks():
    assert R.word_count("### Trend\n- Assets rose [1, 2].\n- Fees fell [3]") == 5


def test_traps_and_gap_questions_keep_their_expected_behavior():
    by_id = {e["id"]: e for e in FX["questions"]}
    for qid in ("Q24", "Q25", "Q28", "Q29", "Q30"):
        assert by_id[qid]["behavior"] == "gap_with_adjacent"
    for qid in ("Q12", "Q19"):
        assert by_id[qid]["behavior"] == "answer_with_boundary"
    assert any("GWIM is not Merrill" in c for c in by_id["Q30"]["caveats"])


def test_number_check_flags_a_figure_not_in_the_cards():
    entry = {"text": "q", "cards": [{"text": "Assets were $4.4 trillion in 2025.", "label": "", "quote": "",
                                     "passage": "", "source_label": ""}],
             "answer_md": "Assets were $4.4 trillion in 2025 [1], up 12% [1].", "caveats": [], "gaps": []}
    assert R.unmatched_numbers(entry) == ["12"]
    assert R.bad_citations({**entry, "answer_md": "x [2]"}) == [2]


# ---------- matching ----------

def test_match_by_id_exact_and_fuzzy():
    q4 = next(e for e in FX["questions"] if e["id"] == "Q4")
    assert R.match("q4", FX)["id"] == "Q4"
    assert R.match(q4["text"], FX)["id"] == "Q4"
    assert R.match("whats merrills advisor growth strategy and how did it change", FX)["id"] == "Q4"
    assert R.match("Merrill standalone profitability", FX)["id"] == "Q30"


def test_no_match_for_an_unprepared_question():
    assert R.match("What is the weather in Paris tomorrow?", FX) is None
    assert R.match("", FX) is None


def test_demo_default_from_query_or_environment(monkeypatch):
    monkeypatch.delenv("CEE_DEMO", raising=False)
    assert R.demo_default({"demo": "1"}) and not R.demo_default({})
    monkeypatch.setenv("CEE_DEMO", "1")
    assert R.demo_default({})


def test_answer_footnotes_link_to_the_cards():
    html = R.answer_html("Fact one [1, 2]. Costs $5 [3].")
    assert 'href="#cee-ev-1"' in html and 'href="#cee-ev-2"' in html and 'href="#cee-ev-3"' in html
    assert "$" not in html


# ---------- the Ask page ----------

def page():
    import streamlit as st

    from cee.app.views import ask_page
    st.session_state.setdefault("demo_mode", True)
    ask_page.render()


def _typed_option_state(self):
    """What the browser sends for a combo box holding typed text (a new option): its string value. AppTest's own
    Selectbox only knows listed options (#301 plan, gap 2)."""
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    ws = WidgetState()
    ws.id = self.id
    if self.value is not None:
        ws.string_value = str(self.value)
    return ws


@pytest.fixture
def demo_app(monkeypatch):
    from streamlit.testing.v1 import element_tree
    monkeypatch.setattr(element_tree.Selectbox, "_widget_state", property(_typed_option_state))
    from cee import ask as pipeline
    from cee.app import components as ui
    from cee.app.views import ask_page

    def boom(*a, **k):
        raise AssertionError("demo mode must not call cee.ask.ask")
    monkeypatch.setattr(pipeline, "ask", boom)
    monkeypatch.setattr(ask_page, "ask", boom)
    monkeypatch.setattr(ask_page, "ask_with_trace", boom)
    monkeypatch.setattr(ui, "corpus_stats", lambda: STATS)
    return AppTest.from_function(page, default_timeout=30)


def _md(at) -> str:
    return "\n".join(m.value for m in at.markdown)


SKIP_FIELDS = {"id", "form_id", "options", "default", "raw_value", "query_param_key", "key", "element_id"}


def _strings(msg) -> list[str]:
    """Every string field of a proto message, nested ones too (options, ids and keys left out)."""
    out = []
    for field, value in msg.ListFields():
        if field.name in SKIP_FIELDS:
            continue
        scalar = isinstance(value, (str, bytes, int, float, bool)) or hasattr(value, "ListFields")
        values = [value] if scalar else list(value)   # a repeated field
        for v in values:
            if isinstance(v, str):
                out.append(v)
            elif hasattr(v, "ListFields"):
                out += _strings(v)
    return out


def page_text(at) -> str:
    """#301: all the text the Ask page shows (markdown, captions, alerts, labels, placeholders, status labels, the
    progress text), from every element and block of the tree, except the Demo toggle's own label."""
    out = []

    def walk(node):
        if getattr(node, "type", "") == "toggle" and getattr(node, "key", None) == "demo_mode":
            return
        if getattr(node, "proto", None) is not None:
            out.extend(_strings(node.proto))
        for child in getattr(node, "children", {}).values():
            walk(child)
    walk(at._tree)
    return html.unescape("\n".join(out))


def data_strings(fx: dict) -> list[str]:
    """What the scan treats as data, not page wording: the fixture's question texts and its cards (passage, evidence
    line, quote, label), plus the W12 planner's verbatim aspect wording (Q21 a9)."""
    out = []
    for e in fx["questions"]:
        out.append(e["text"])
        out += list(e.get("aspects") or [])
        for c in e.get("cards") or []:
            out += [c.get(k, "") for k in ("passage", "text", "quote", "label")]
    return [html.unescape(s) for s in out if s]


def test_pick_and_ask_replays_cards_then_answer(demo_app, monkeypatch):
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    assert not at.exception
    assert at.toggle(key="demo_mode").value is True
    entry = R.match("Q4", FX)
    at.selectbox(key="demo_question").select(entry["text"]).run()
    at.button[0].click().run()
    assert not at.exception and not at.error
    md = _md(at)
    assert "**Plan:**" in md and 'id="cee-ev-1"' in md and 'href="#cee-ev-1"' in md
    assert f'id="cee-ev-{len(entry["cards"])}"' in md
    assert at.session_state["last_answer_demo"][0] == "Q4"
    assert at.get("status")[0].label.startswith("How this answer was built: 9 steps")
    at.run()   # a rerun redraws the answer from session state, no replay
    assert not at.exception and 'href="#cee-ev-1"' in _md(at) and not at.get("status")


def test_one_question_combo_box_with_the_live_label(demo_app):
    """#301: no separate prepared-question widget; the one question widget is a selectbox labelled "Question" that
    lists the 30 questions and accepts new text."""
    at = demo_app.run()
    assert not at.main.text_input and len(at.main.selectbox) == 1
    box = at.main.selectbox[0]
    assert box.label == "Question" and box.proto.accept_new_options
    assert box.options == [e["text"] for e in FX["questions"]]
    from cee.app.views.ask_page import ASK_PLACEHOLDER
    assert box.proto.placeholder == ASK_PLACEHOLDER


@pytest.mark.parametrize("qid", ["Q4", "Q21", "Q30"])
def test_no_tell_words_on_the_page_after_a_replay(demo_app, monkeypatch, qid):
    """#301: pick a question, click Ask, scan every text the page shows (status trace, bar, plan, answer, caveats,
    footer): no demo / prepared / replay word outside the toggle label and the data (question texts, cards)."""
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    assert R.tells(page_text(at), data_strings(FX)) == []   # the empty page
    at.selectbox(key="demo_question").select(R.match(qid, FX)["text"]).run()
    at.button[0].click().run()
    assert not at.exception and at.session_state["last_answer_demo"][0] == qid
    text = page_text(at)
    assert "How this answer was built" in text and "evidence cards" in text
    assert R.tells(text, data_strings(FX)) == []
    assert R.provider_words(text, data_strings(FX), R.model_ids(FX)) == []   # #303
    at.run()   # the redraw from session state
    assert R.tells(page_text(at), data_strings(FX)) == []
    assert R.provider_words(page_text(at), data_strings(FX), R.model_ids(FX)) == []


def test_typed_text_is_matched(demo_app, monkeypatch):
    """A typed question (a new option of the combo box) is matched to the closest of the 30."""
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app
    at.session_state["demo_question"] = "whats merrills advisor growth strategy and how did it change"
    at.run()
    at.button[0].click().run()
    assert not at.exception and at.session_state["last_answer_demo"][0] == "Q4"


def test_unmatched_question_gets_the_live_no_evidence_result(demo_app):
    at = demo_app
    at.session_state["demo_question"] = "What is the weather in Paris tomorrow?"
    at.run()
    at.button[0].click().run()
    assert not at.exception
    assert at.session_state["last_answer_demo"] is None
    md = _md(at)
    assert "No evidence" in md and "No stored document matches this question" in md
    assert R.tells(page_text(at), data_strings(FX)) == []


def test_replay_finishes_within_five_seconds(demo_app):
    at = demo_app
    at.session_state["demo_question"] = "Q30"
    at.run()
    t0 = time.perf_counter()
    at.button[0].click().run()
    took = time.perf_counter() - t0
    assert not at.exception
    assert at.session_state["last_answer_demo"][1] <= R.MAX_REPLAY_S
    assert took <= R.MAX_REPLAY_S + 2.0   # AppTest overhead on top of the replay itself


def test_toggle_off_is_the_live_page(monkeypatch):
    from cee.app import components as ui
    monkeypatch.setattr(ui, "corpus_stats", lambda: STATS)

    def live():
        import streamlit as st

        from cee.app.views import ask_page
        st.session_state.setdefault("demo_mode", False)
        ask_page.render()
    at = AppTest.from_function(live).run()
    assert not at.exception
    box = at.selectbox(key="live_question")   # live: the same typeable combo box, listing the bank questions
    assert box.label == "Question" and box.proto.accept_new_options and len(box.options) == 30
    assert "Question" not in [t.label for t in at.text_input]
    assert "No question yet" in _md(at)


# ---------- the builder (fake client, fake chunk rows: no database, no paid call) ----------

class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Usage:
    input_tokens, output_tokens = 5000, 700


class _Resp:
    stop_reason = "end_turn"
    usage = _Usage()

    def __init__(self, text):
        self.content = [_Block(text)]

    def to_dict(self):
        return {"content": [{"type": "text", "text": self.content[0].text}]}


def test_builder_writes_the_fixture_with_one_call_per_question(monkeypatch, tmp_path):
    import importlib.util
    from pathlib import Path

    from cee.answer import llm
    spec = importlib.util.spec_from_file_location(
        "build_demo_fixture", Path(__file__).resolve().parents[1] / "scripts" / "build_demo_fixture.py")
    B = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(B)

    def rows(ids):
        return {i: {"chunk_id": i, "doc_id": i.split("#")[0], "entity_id": "MS", "segment": None, "doc_type": "10-K",
                    "source_tier": 2, "published_at": "2026-01-01", "period_end": None, "section": "s", "page": None,
                    "text": "Stored passage text.", "date_basis": "source"} for i in ids}
    sent = []
    reply = {"text": "In short, the documents say this [1].\n\n### Caveats and gaps\nLittle else [2]."}

    class Client:
        class messages:
            @staticmethod
            def create(**req):
                sent.append(req)
                return _Resp(reply["text"])
    monkeypatch.setattr(B, "chunk_rows", rows)
    monkeypatch.setattr(B, "RUN_DIR", tmp_path)
    monkeypatch.setattr(llm, "anthropic_client", lambda: Client())
    out = tmp_path / "fixture.json"
    with pytest.raises(SystemExit):   # the cap is checked before the first call
        B.build("anthropic", None, "demo-t", 29, out)
    assert not sent
    assert B.build("anthropic", None, "demo-t", 30, out) == 0
    assert len(sent) == 30 and {r["model"] for r in sent} == {"claude-opus-5-5"}
    fx = R.load_fixture(out)
    assert len(fx["questions"]) == 30 and fx["model"] == "claude-opus-5-5"
    assert all(len(e["cards"]) <= B.CARD_CAP.get(e["id"], B.MAX_CARDS) for e in fx["questions"])
    assert len(list((tmp_path / "raw").glob("*-demo-t.json"))) == 30
    assert B.build("anthropic", None, "demo-t", 0, out) == 0 and len(sent) == 30   # saved outputs reused
    assert B.build("anthropic", ["Q4"], "demo-u", 1, out) == 0 and len(sent) == 31   # one re-run
    # #301: an answer over the word cap (or with a tell word) is rejected: the fixture stays as it was
    before = out.read_text(encoding="utf-8")
    reply["text"] = "Word " * 251 + "[1]."
    assert B.build("anthropic", ["Q5"], "demo-v", 1, out) == 1 and len(sent) == 32
    assert out.read_text(encoding="utf-8") == before and (tmp_path / "fixture-rejected-demo-v.json").exists()
    reply["text"] = "This prepared answer says so [1]."
    assert B.build("anthropic", ["Q6"], "demo-w", 1, out) == 1 and out.read_text(encoding="utf-8") == before
    fx = R.load_fixture(out)
    assert all(B.entry_problems(e) == [] for e in fx["questions"])
    named = {**fx["questions"][0], "plan_text": "Decomposing the question (deepseek, one call): a1"}   # #303
    assert any(p.startswith("provider or model names") for p in B.entry_problems(named))
    assert "(one call)" in fx["questions"][0]["plan_text"] and not R.provider_words(fx["questions"][0]["plan_text"])
    assert next(s for s in fx["questions"][0]["stages"] if s["stage"] == "synthesize")["text"] == \
        "Synthesizing the answer from the evidence matrix (one call)"   # #303: no provider


# ---------- #301: the footer, the feedback form and Enter on typed text, as live ----------

FOOTER_RE = (r'<div class="cee-meta">Query #\d+ \| firms: [^|]+ \| filters: [^|]+ \| \d+ passages found \| '
             r'LLM called: True</div>')   # #303: no model field


def test_footer_and_feedback_form_as_live_and_nothing_saved(demo_app, monkeypatch):
    import re

    from cee.app.views import ask_page

    def no_save(*a, **k):
        raise AssertionError("demo mode must not save feedback")
    monkeypatch.setattr(ask_page, "save_feedback", no_save)
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    at.selectbox(key="demo_question").select(R.match("Q4", FX)["text"]).run()
    at.button[0].click().run()
    footer = next(m.value for m in at.markdown if "cee-meta" in m.value)
    assert re.fullmatch(FOOTER_RE, footer), footer
    n = int(re.search(r"Query #(\d+)", footer).group(1))
    assert "**Feedback on this answer**" in _md(at)
    at.radio[0].set_value("Helpful")
    at.button(key="FormSubmitter:feedback-%d-Send feedback" % n).click().run()
    assert not at.exception
    assert at.success and at.success[0].value == f"Feedback saved for query #{n}."
    assert re.fullmatch(FOOTER_RE, next(m.value for m in at.markdown if "cee-meta" in m.value))   # redrawn as before


def test_log_line_names_the_query_number_as_live(demo_app, monkeypatch):
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    at.selectbox(key="demo_question").select(R.match("Q30", FX)["text"]).run()
    at.button[0].click().run()
    assert "Saving the query: query #" in page_text(at)


def test_enter_on_typed_text_runs_ask_at_once(demo_app, monkeypatch):
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    at.selectbox(key="demo_question").set_value("Merrill standalone profitability").run()   # typed, then Enter
    assert not at.exception and at.session_state["last_answer_demo"][0] == "Q30"


def test_picking_a_listed_question_waits_for_ask(demo_app, monkeypatch):
    monkeypatch.setattr(R, "_sleep", lambda s: None)
    at = demo_app.run()
    at.selectbox(key="demo_question").select(R.match("Q4", FX)["text"]).run()
    assert "last_answer_demo" not in at.session_state
    at.button[0].click().run()
    assert at.session_state["last_answer_demo"][0] == "Q4"


def test_enter_after_a_pick_script_is_on_the_page_and_hidden(demo_app):
    """#303: the hidden "Add:" row was the way round Streamlit's ignored first Enter after a mouse pick; the page now
    carries a script (in a container hidden by CSS) that clears that flag after a pick, so Enter runs typed text."""
    from cee.app import components as ui
    from cee.app.views.ask_page import DEMO_ENTER_JS
    at = demo_app.run()
    assert any(DEMO_ENTER_JS.strip() in h.proto.body for h in at.get("html"))
    assert ".st-key-cee-demo-js,.st-key-cee-swipe-js{display:none}" in ui.CSS
    assert '[data-key="__creatable__"]' in str(ui.CSS)


def test_demo_toggle_is_the_last_sidebar_item_not_pinned(demo_app):
    """The toggle sits at the bottom of the sidebar, out of sight while it is closed (a phone visitor does not see it
    on arrival); it is no longer pinned to the window corner."""
    from cee.app import components as ui
    at = demo_app.run()
    assert [t.key for t in at.sidebar.toggle] == ["demo_mode"]
    assert at.sidebar.toggle[0].value is True
    assert "position:fixed" not in ui.CSS.split(".st-key-cee-demo{", 1)[1].split("}", 1)[0]


def test_swipe_script_closes_the_sidebar_and_chips_wrap():
    """Phones: a left swipe on the open sidebar clicks its collapse button; chips wrap instead of squeezing the id."""
    from cee.app import components as ui
    assert "stSidebarCollapseButton" in ui.SWIPE_JS and "touchend" in ui.SWIPE_JS
    assert ".cee-chip{flex-wrap:wrap" in ui.CSS and "@media (max-width:640px)" in ui.CSS
