"""Ask page trace: collapsed after the answer, failed stage marked and its error shown (#80)."""
from streamlit.testing.v1 import AppTest

from cee import ask as pipeline
from cee.retrieve.fts import Query


def page():
    from cee.app.views.ask_page import ask_with_trace
    ask_with_trace("What is Merrill's standalone profitability?")


def page_and_footer():
    """#303: the live run, then the answer's footer and feedback form, as the Ask page draws them."""
    from cee.app.views.ask_page import answer_footer, ask_with_trace
    r = ask_with_trace("What is Merrill's standalone profitability?")
    answer_footer(r, {})


def trace_text(at) -> str:
    return " ".join(m.value for m in at.markdown if "cee-trace" in m.value)


def test_trace_stays_collapsed_after_the_answer(monkeypatch):
    monkeypatch.setattr(pipeline, "resolve", lambda q: Query(question=q, entities=["MER"]))
    monkeypatch.setattr(pipeline, "search", lambda q, plan=None, **kw: [])
    monkeypatch.setattr(pipeline, "_log", lambda r, p: 1)
    at = AppTest.from_function(page).run()
    assert not at.exception and not at.error
    box = at.get("status")[0]
    assert box.label.startswith(f"How this answer was built: {len(pipeline.STAGES)} steps")   # #248: 9
    assert "No passages found: no model call" in trace_text(at)


def test_failed_stage_is_marked_and_error_shown(monkeypatch):
    monkeypatch.setattr(pipeline, "resolve", lambda q: Query(question=q, entities=["MER"]))

    def broken(q, plan=None, **kw):
        raise RuntimeError("database is down")
    monkeypatch.setattr(pipeline, "search", broken)
    monkeypatch.setattr(pipeline, "_log_attempt", lambda *a, **k: None)   # #277: no row in the local database
    at = AppTest.from_function(page).run()
    assert at.get("status")[0].label == "Searching 1 sub-question: failed (RuntimeError: database is down)"
    assert 'class="failed"' in trace_text(at)
    assert "database is down" in at.error[0].value
    assert [b.label for b in at.button] == ["Retry"]   # #277: Retry after any failure, not only a stall


def test_plan_and_evidence_show_before_the_answer_trace(monkeypatch):
    """#272: the plan line and the evidence cards are drawn during the build (mock, 0 calls)."""
    from tests.test_ask_progress import HITS
    monkeypatch.setattr(pipeline, "resolve", lambda q: Query(question=q, entities=["MER"]))
    monkeypatch.setattr(pipeline, "search", lambda q, plan=None, **kw: HITS)   # exp/hybrid: ask() calls modes.search
    monkeypatch.setattr(pipeline, "_log", lambda r, p: 1)
    at = AppTest.from_function(page).run()
    assert not at.exception and not at.error
    texts = [m.value for m in at.markdown]
    plan_i = next(i for i, t in enumerate(texts) if t.startswith("**Plan:**"))
    ev_i = next(i for i, t in enumerate(texts) if "EVIDENCE - Merrill" in t)
    assert plan_i < ev_i and "BAC-10K-2025#244" in texts[ev_i]


def test_live_page_names_no_provider_or_model(monkeypatch):
    """#303: after a live mock Ask (trace, plan, evidence, answer, footer) the page text has no provider or model
    name and no "model:" footer field. The retrieved passages are data and are left out of the scan."""
    from cee.app.demo.replay import model_ids, provider_words
    from tests.test_ask_progress import HITS
    from tests.test_demo_mode import page_text
    monkeypatch.setattr(pipeline, "resolve", lambda q: Query(question=q, entities=["MER"]))
    monkeypatch.setattr(pipeline, "search", lambda q, plan=None, **kw: HITS)   # exp/hybrid: ask() calls modes.search
    monkeypatch.setattr(pipeline, "_log", lambda r, p: 1)
    at = AppTest.from_function(page_and_footer).run()
    assert not at.exception and not at.error
    text = page_text(at)
    assert "LLM called" in text and "How this answer was built" in text
    data = [h.text for h in HITS] + [h.title for h in HITS if getattr(h, "title", None)]
    assert provider_words(text, data, model_ids()) == [], provider_words(text, data, model_ids())
