"""Demo mode (#299): replay a prepared answer for one of the 30 eval questions in the live Ask layout.

The fixture (src/cee/app/demo/fixture.json) is built once, offline, by scripts/build_demo_fixture.py: evidence cards
from the W12 fts run (docs/results/w12-latency/b-fts/) with the stored chunk text, and one narrative answer per
question. Nothing here calls a model, the retrieval layer or cee.ask.ask: the replay only draws what the fixture holds,
with short waits so the progress bar, the plan, the evidence cards and the answer appear in the live order.
"""
from __future__ import annotations

import difflib
import functools
import json
import os
import re
import time
from html import escape
from pathlib import Path

FIXTURE_PATH = Path(__file__).with_name("fixture.json")
MAX_REPLAY_S = 5.0          # the whole replay, Ask to the full answer (issue #299)
STAGE_BUDGET_S = 3.6        # the fixture's stage seconds add up to this (typical 3-4 s)
MATCH_CUTOFF = 0.6
MAX_WORDS = 250             # hard cap on an answer's words (#301; target about 150-220)
# #301: words that would give the mode away; none may be visible outside the toggle's own label
TELL_RE = re.compile(r"\b(demo|prepared|replay\w*)\b", re.IGNORECASE)
# #303: no provider or model name on the page, live or demo
PROVIDER_RE = re.compile(r"\b(deepseek[\w.-]*|anthropic|openai|claude[\w.-]*|gpt-[\w.-]+|mock)\b|\bmodel:",
                         re.IGNORECASE)
EVIDENCE_HEADING = "Evidence so far"
EVIDENCE_FINAL_HEADING = "Evidence"
PLAN_HEADING = "Plan"
STOPWORDS = {"the", "and", "for", "what", "how", "has", "have", "its", "their", "with", "about", "does", "did", "each",
             "are", "is", "of", "in", "on", "to", "a", "an", "do", "these", "five", "this", "that", "who", "which"}

CITE_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
QUARTER_RE = re.compile(r"(?<![\w.])[1-4]Q\s?(\d{4}|\d{2})(?!\d)")
NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


# ---------- switch ----------

def demo_default(query_params=None) -> bool:
    """On when the URL has ?demo=1 or the environment has CEE_DEMO=1 (the launch scripts set it)."""
    on = ("1", "true", "on", "yes")
    qp = query_params.get("demo") if query_params is not None else None
    return str(qp or "").strip().lower() in on or os.getenv("CEE_DEMO", "").strip().lower() in on


# ---------- fixture ----------

@functools.lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_fixture(path: Path | str | None = None) -> dict:
    """The fixture, cached by path and modification time (a rebuilt fixture is picked up without a restart)."""
    p = Path(path or FIXTURE_PATH)
    return _load(str(p), p.stat().st_mtime)


def entries(fixture: dict | None = None) -> list[dict]:
    return list((fixture or load_fixture())["questions"])


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).casefold()).split())


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) > 2 and w not in STOPWORDS}


def match(question: str, fixture: dict | None = None, cutoff: float = MATCH_CUTOFF) -> dict | None:
    """The prepared entry for a typed question: an id ("Q4"), the exact text, else the closest text. Close means a
    difflib ratio >= cutoff, or (two or more content words typed) at least that share of the typed words in the
    question. None when nothing is close (the page then shows the live "No evidence" result, #301)."""
    text = (question or "").strip()
    if not text:
        return None
    qs = entries(fixture)
    by_id = {e["id"].casefold(): e for e in qs}
    if text.casefold() in by_id:
        return by_id[text.casefold()]
    norm = _norm(text)
    for e in qs:
        if _norm(e["text"]) == norm:
            return e
    typed = _words(text)
    best, best_score = None, 0.0
    for e in qs:
        ratio = difflib.SequenceMatcher(None, norm, _norm(e["text"])).ratio()
        overlap = len(typed & _words(e["text"])) / len(typed) if len(typed) >= 2 else 0.0
        score = max(ratio, overlap) + ratio / 100   # the ratio breaks ties between full overlaps
        if score > best_score:
            best, best_score = e, score
    return best if best_score >= cutoff else None


# ---------- checks (the builder and the tests use the same ones) ----------

def cited_numbers(answer_md: str) -> list[int]:
    """Every card number cited as [n] or [n, m] in the answer, in order."""
    out: list[int] = []
    for m in CITE_RE.finditer(answer_md or ""):
        out += [int(x) for x in re.split(r"\s*[,;]\s*", m.group(1))]
    return out


def bad_citations(entry: dict) -> list[int]:
    """Cited numbers that are not a card of this entry."""
    n = len(entry.get("cards") or [])
    return [k for k in cited_numbers(entry.get("answer_md", "")) if not 1 <= k <= n]


def _numbers(text: str) -> set[str]:
    out = set()
    for m in NUMBER_RE.finditer(text or ""):
        v = m.group(0).replace(",", "").rstrip(".")
        if "." in v:
            v = v.rstrip("0").rstrip(".")
        out.add(v.lstrip("0") or "0")
    return out


def card_text(entry: dict) -> str:
    """Everything the answer may take a figure from: the question, the cards (evidence line, quote, passage, source
    label) and the code's caveats and gaps."""
    parts = [entry.get("text", "")]
    for c in entry.get("cards") or []:
        parts += [c.get("label", ""), c.get("text", ""), c.get("quote", ""), c.get("passage", ""),
                  c.get("source_label", ""), c.get("differs_because", "")]
    parts += list(entry.get("caveats") or [])
    parts += [g.get("what", "") for g in entry.get("gaps") or []]
    return "\n".join(parts)


def unmatched_numbers(entry: dict) -> list[str]:
    """Numbers in the answer (citation markers left out) that appear nowhere in the question's cards (ground rule 4:
    no figure that is not traceable). A cheap code check: a figure must be copied, never computed or recalled."""
    body = CITE_RE.sub(" ", entry.get("answer_md", ""))
    body = re.sub(r"(?m)^#+.*$", " ", body)   # headings carry no figures of their own
    # "3Q25" / "3Q 2025": a quarter named from the source's date; its year must still be in the cards
    body = QUARTER_RE.sub(lambda m: " " + (m.group(1) if len(m.group(1)) == 4 else "20" + m.group(1)), body)
    allowed = _numbers(card_text(entry))
    return sorted(_numbers(body) - allowed, key=lambda v: (len(v), v))


def word_count(answer_md: str) -> int:
    """Words a reader sees: citation markers, heading marks and bullets are not words; a word holds a letter or digit."""
    body = CITE_RE.sub(" ", answer_md or "")
    return sum(1 for w in body.split() if re.search(r"[A-Za-z0-9]", w))


LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
URL_RE = re.compile(r"https?://\S+")


def strip_links(answer_md: str) -> str:
    """#301: a markdown link the writer copied from a passage keeps its text and loses its URL. Ground rule 2: an
    answer cites stored documents by card ([n] -> chunk), never by a web address; live answers show none."""
    return LINK_RE.sub(r"\1", answer_md or "")


def tells(text: str, allowed=()) -> list[str]:
    """#301: each demo / prepared / replay word in text, after removing the allowed data strings (copied verbatim
    from a source, e.g. the W12 planner's own aspect wording)."""
    for a in sorted((a for a in allowed if a), key=len, reverse=True):
        text = text.replace(a, " ")
    return [m.group(0) for m in TELL_RE.finditer(text or "")]


def model_ids(fixture: dict | None = None) -> set[str]:
    """#303: the configured model ids (cee.config) and, given a fixture, the ids it records, for provider_words."""
    from cee.config import settings
    s = settings()
    ids = {s.llm_model, s.openai_model, s.deepseek_model, s.deepseek_model_map}
    if fixture:
        ids |= {fixture.get("model") or ""} | {(e.get("writer") or {}).get("model") or ""
                                               for e in fixture.get("questions") or []}
    return {i for i in ids if i and i not in ("mock", "rules")}


def provider_words(text: str, allowed=(), ids=()) -> list[str]:
    """#303: each provider or model name in text (deepseek, anthropic, openai, claude*, gpt-*, mock, the footer's
    old "model:" field, and any model id in ids), after removing the allowed data strings (corpus text such as a card
    passage that names a firm's AI partner, and question texts). Display only: logs keep the provider."""
    for a in sorted((a for a in allowed if a), key=len, reverse=True):
        text = (text or "").replace(a, " ")
    text = text or ""
    found = [m.group(0) for m in PROVIDER_RE.finditer(text)]
    return found + [i for i in ids if i and i.casefold() in text.casefold()]


def fixture_provider_words(entry: dict) -> list[str]:
    """#303: provider or model names in what the page shows from the fixture besides the answer: every stage's trace
    text, the plan line and a log text (the same texts as fixture_tells)."""
    texts = [s.get("text", "") for s in entry.get("stages") or []] + [entry.get("plan_text", ""), entry.get("log", "")]
    return [w for t in texts for w in provider_words(t or "", entry.get("aspects") or [])]


def fixture_tells(entry: dict) -> list[str]:
    """#301: tell words in what the page shows from the fixture besides the answer: every stage's trace text, the
    plan line and a log text. The only allowance is the W12 planner's aspect wording (entry["aspects"], checked equal
    to the W12 report by the builder): Q21's a9 asks which firm "appears most prepared" for the wealth transfer."""
    allowed = list(entry.get("aspects") or [])
    texts = [s.get("text", "") for s in entry.get("stages") or []] + [entry.get("plan_text", ""), entry.get("log", "")]
    return [w for t in texts for w in tells(t or "", allowed)]


# ---------- drawing ----------

_sleep = time.sleep

def answer_html(answer_md: str) -> str:
    """The answer's markdown with each [n] turned into a footnote link to evidence card n (#cee-ev-n), as live.
    Model text is escaped first; $ would start LaTeX in st.markdown (#99), so it becomes an entity."""
    from cee.app.components import EVIDENCE_ANCHOR
    text = escape(answer_md or "", quote=False).replace("$", "&#36;")

    def link(m: re.Match) -> str:
        nums = [int(x) for x in re.split(r"\s*[,;]\s*", m.group(1))]
        links = "".join(f'<a href="#{EVIDENCE_ANCHOR}{n}" title="Evidence card {n}">[{n}]</a>' for n in nums)
        return f'<sup class="cee-fn">{links}</sup>'
    return CITE_RE.sub(link, text)


def _hits(card: dict) -> list:
    from cee.retrieve.fts import Hit
    out = []
    for h in card.get("hits") or []:
        out.append(Hit(chunk_id=h["chunk_id"], doc_id=h.get("doc_id", ""), entity_id=h.get("entity_id"),
                       segment=h.get("segment"), doc_type=h.get("doc_type", ""), source_tier=h.get("source_tier") or 0,
                       published_at=h.get("published_at") or "", period_end=h.get("period_end"),
                       section=h.get("section"), page=h.get("page"), rank=0.0, text="",
                       date_basis=h.get("date_basis") or "source"))
    return out


def live_card(card: dict) -> dict:
    """A fixture card in the shape the live page draws ({label, text, hits})."""
    return {"label": card["label"], "text": card["text"], "hits": _hits(card)}


def evidence_list(entry: dict) -> None:
    import streamlit as st
    cards = entry.get("cards") or []
    if not cards:
        return
    st.markdown(f"**{EVIDENCE_FINAL_HEADING}**")
    st.caption("Every passage the answer cites, each from a stored document; footnote [n] in the answer opens card n.")
    from cee.answer.validate import source_label

    from cee.app import components as ui
    for n, card in enumerate(cards, start=1):   # as the live card, plus why an adjacent card differs
        chips = [(h.chunk_id, h.source_tier, source_label(h), True) for h in _hits(card)]
        ui.claim_card(n, card["text"], chips, label=card["label"], note=card.get("differs_because") or "",
                      anchor=True)


def answer_body(entry: dict) -> None:
    """The prepared answer: behavior heading, the narrative with [n] footnotes, then the code's caveats and gaps."""
    import streamlit as st

    from cee.app import components as ui
    from cee.app.views.ask_page import BEHAVIOR_HELP, BEHAVIOR_TEXT
    behavior = entry.get("behavior") or "answer"
    ui.behavior_header(BEHAVIOR_TEXT.get(behavior, "Answer"), behavior)
    st.caption(BEHAVIOR_HELP.get(behavior, ""))
    with st.container(key="cee-demo-answer"):   # styled like the live answer (components.CSS, .st-key-cee-demo-answer)
        st.markdown(answer_html(entry.get("answer_md", "")), unsafe_allow_html=True)
    for cav in entry.get("caveats") or []:
        ui.caveat_box(cav)
    for g in entry.get("gaps") or []:
        ui.gap_box(g.get("what", ""), g.get("suggested_source", ""), [])


def footer_firms(entry: dict) -> str:
    """The question's firms as the live footer lists them (ask_page.footer_firms over the W12 run's query: covered
    firms, then "(no documents)" and "(on the theme)" ones); the builder stores it."""
    if entry.get("footer_firms"):
        return entry["footer_firms"]
    first = next((s.get("text", "") for s in entry.get("stages") or [] if s.get("stage") == "resolve"), "")
    return first.split("firms ", 1)[1] if "firms " in first else "none"


def next_query_id() -> int | None:
    """#301: the number live would give this question's query_log row (the next query_id), read only: nothing is
    written. None without a database."""
    try:
        from cee.db import connect
        with connect() as conn:
            row = conn.execute("SELECT coalesce(max(query_id), 0) + 1 AS n FROM query_log").fetchone()
        return int(row["n"])
    except Exception:   # no database (tests): the footer then numbers the question from its id
        return None


def meta_for(entry: dict, filters_text: str = "none") -> dict:
    """What the footer, the log stage and the feedback form show for one Ask (#301: live's fields)."""
    n = next_query_id()
    return {"query_id": n if n is not None else 1000 + int(entry["id"][1:]), "filters": filters_text}


def footer(entry: dict, fixture: dict | None = None, meta: dict | None = None) -> None:
    """The meta line and the feedback form under the answer, exactly live's (ask_page.answer_footer): query number,
    firms, filters, passages found, LLM called (#303: no model field). The feedback form looks and acts like live's but writes
    nothing. The container key (cee-answer-meta-Qn) tells the verify driver which answer finished; it is not text."""
    import streamlit as st

    from cee.app.views.ask_page import feedback_form
    meta = meta or meta_for(entry)
    with st.container(key=f"cee-answer-meta-{entry['id']}"):
        st.markdown(f'<div class="cee-meta">Query #{meta["query_id"]} | firms: {escape(footer_firms(entry))} | '
                    f'filters: {escape(meta.get("filters") or "none")} | {entry.get("passages") or 0} passages found | '
                    f'LLM called: True</div>',
                    unsafe_allow_html=True)
    feedback_form(meta["query_id"], save=lambda *a: "saved")


def show(entry: dict, fixture: dict | None = None, meta: dict | None = None) -> None:
    """An answer on a later rerun, as live redraws one (ask_page.show_answer): answer, boxes, evidence list, footer
    and feedback. No waiting, no call."""
    answer_body(entry)
    evidence_list(entry)
    footer(entry, fixture, meta)


def replay(entry: dict, fixture: dict | None = None, sleep=None, meta: dict | None = None) -> float:
    """Draw the prepared run in the slots the live flow uses: progress bar and step trace, the plan, the evidence
    cards one by one (during the extract stage), then the answer above them and the full evidence list. Returns the
    seconds from start to the full answer. `sleep` is injectable (default: _sleep, which tests may patch); `meta`
    (meta_for) gives the query number the log line, footer and feedback form show, as live's."""
    sleep = sleep or _sleep
    meta = meta or meta_for(entry)
    import streamlit as st

    from cee.app import components as ui
    from cee.app.views.ask_page import _draw_cards
    start = time.perf_counter()
    stages = entry.get("stages") or []
    cards = [live_card(c) for c in entry.get("cards") or []]
    bar = st.progress(0.0, text="Reading the question")
    plan_slot = st.empty()
    answer_slot = st.empty()
    ev_slot = st.empty()
    evidence = ev_slot.container()
    box = st.status("Building the answer", expanded=True)   # the live labels (#301: no demo wording)
    slot = box.empty()
    steps: dict[str, tuple[str, str]] = {}
    total = len(stages) or 1
    for i, s in enumerate(stages):
        done_text = f'{s["text"]}: query #{meta["query_id"]}' if s["stage"] == "log" else s["text"]   # as live
        steps[s["stage"]] = ("running", s["text"])
        bar.progress(min(1.0, i / total), text=s["text"])
        ui.trace_lines(list(steps.values()), slot)
        wait = float(s.get("seconds") or 0.0)
        if s["stage"] == "extract" and cards:   # the cards land one by one while the extract stage runs
            step = wait / len(cards)
            for k in range(len(cards)):
                sleep(step)
                _draw_cards(evidence, cards[:k + 1], k)
        else:
            sleep(wait)
        steps[s["stage"]] = ("done", done_text)
        if s["stage"] == "decompose" and entry.get("plan_text"):
            plan_slot.markdown(f"**{PLAN_HEADING}:** {escape(entry['plan_text'])}", unsafe_allow_html=True)
        if s["stage"] == "synthesize":   # the answer shows once, above the evidence (live layout, #291)
            with answer_slot.container():
                answer_body(entry)
        ui.trace_lines(list(steps.values()), slot)
    if not any(s["stage"] == "extract" for s in stages):
        _draw_cards(evidence, cards, 0)
    if not any(s["stage"] == "synthesize" for s in stages):
        with answer_slot.container():
            answer_body(entry)
    with ev_slot.container():
        evidence_list(entry)
    bar.empty()
    took = time.perf_counter() - start
    box.update(label=f"How this answer was built: {len(steps)} steps in {took:.1f} s",
               state="complete", expanded=False)
    footer(entry, fixture, meta)
    return took
