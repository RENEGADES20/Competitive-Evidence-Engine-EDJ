"""UI components for every page. Look and colours: docs/DESIGN.md.

All extra CSS is the CSS constant below (injected once per page by inject_css). Components
return nothing and draw with Streamlit built-ins or small HTML blocks. JavaScript only where CSS cannot do it:
SWIPE_JS below (close the sidebar with a swipe) and the combo-box Enter fix in views/ask_page.py.
"""
from __future__ import annotations

from html import escape
from urllib.parse import quote

import streamlit as st

from cee.answer.validate import TIER_LABELS

# Palette (contrast pairs in docs/DESIGN.md)
INK, PAPER, SURFACE, MUTED, LINE = "#1C2321", "#F3F1EA", "#FFFFFF", "#57534E", "#D6D3CB"
LIME, ORANGE, SUNKEN = "#D4F53C", "#C2410C", "#ECEAE3"

# tier -> (background, text). The text label is always shown; colour is only a second cue.
TIER_COLORS = {
    1: (INK, LIME),            # licensed
    2: ("#E7E5DE", INK),       # filing
    3: ("#E0E7FF", "#3730A3"),  # IR
    4: ("#FFEDD5", "#9A3412"),  # trade press (indicative only)
    5: ("#F3E8FF", "#6B21A8"),  # research
}

CSS = f"""
<style>
/* iOS Safari enlarges text inside blocks wider than the screen unless the root says not to (Streamlit sets
   it on body only) */
html{{-webkit-text-size-adjust:100%;text-size-adjust:100%}}
.cee-mono{{font-family:'JetBrains Mono',monospace}}
.cee-ticker{{background:{INK};color:#F5F5F4;overflow:hidden;white-space:nowrap;border-radius:6px;margin-bottom:1.4rem}}
.cee-ticker .track{{display:inline-block;padding:.5rem 0;animation:cee-scroll 45s linear infinite;
  font-family:'JetBrains Mono',monospace;font-size:.78rem;letter-spacing:.08em;font-weight:600}}
.cee-ticker:hover .track{{animation-play-state:paused}}
.cee-ticker span{{margin:0 1.1rem}} .cee-ticker .sep{{color:{LIME}}}
@keyframes cee-scroll{{from{{transform:translateX(0)}}to{{transform:translateX(-50%)}}}}
@media (prefers-reduced-motion:reduce){{.cee-ticker .track{{animation:none}}}}
.cee-eyebrow{{font-family:'JetBrains Mono',monospace;letter-spacing:.16em;font-size:.78rem;color:{MUTED};
  display:flex;align-items:center;gap:.8rem;text-transform:uppercase}}
.cee-eyebrow:before{{content:'';width:40px;height:2px;background:{ORANGE}}}
.cee-hero{{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:3rem;line-height:1.05;color:{INK};margin:.5rem 0 .6rem}}
.cee-hero em{{font-style:normal;color:{ORANGE}}}
.cee-card{{background:{INK};color:#F5F5F4;border-radius:14px;padding:1.3rem 1.5rem;transform:rotate(2deg);
  box-shadow:0 18px 36px rgba(28,35,33,.18);margin-top:1.2rem}}
.cee-card .k{{font-family:'JetBrains Mono',monospace;font-size:.72rem;letter-spacing:.1em;color:#D6D3D1}}
.cee-card .v{{font-family:'Space Grotesk',sans-serif;font-size:clamp(1.05rem,1.9vw,1.45rem);overflow-wrap:anywhere;font-weight:700;margin:.9rem 0 1rem;color:{LIME}}}
.cee-card .row{{display:flex;gap:1.6rem;flex-wrap:wrap}}
.cee-card .row b{{display:block;font-family:'Space Grotesk',sans-serif;font-size:1.3rem;color:#F5F5F4}}
.cee-claim{{background:{SURFACE};border:1px solid {LINE};border-radius:12px;padding:.95rem 1.1rem;margin-bottom:.7rem;color:{INK}}}
.cee-claim .n{{font-family:'JetBrains Mono',monospace;font-weight:700;background:{LIME};color:{INK};
  padding:.05rem .4rem;border-radius:4px;margin-right:.55rem}}
.cee-claim .lbl{{font-family:'JetBrains Mono',monospace;font-size:.72rem;letter-spacing:.1em;color:{MUTED}}}
.cee-claim .src{{color:{MUTED};font-size:.85rem;margin-top:.35rem}}
.cee-chip{{display:inline-flex;gap:.45rem;align-items:center;padding:.18rem .3rem .18rem .65rem;border:1px solid {INK};
  border-radius:999px;margin:.5rem .35rem 0 0;background:{SURFACE}}}
.cee-chip a,.cee-chip .id{{font-family:'JetBrains Mono',monospace;font-size:.78rem;color:{INK} !important;text-decoration:none !important}}
.cee-chip:hover{{background:{LIME}}}
/* narrow screens: the tier badge drops under the chunk id instead of squeezing it to a column of fragments */
.cee-chip{{flex-wrap:wrap;max-width:100%;row-gap:.25rem}}
.cee-chip a,.cee-chip .id{{flex:0 1 auto;min-width:0;overflow-wrap:anywhere}}
.cee-cite{{display:inline-flex;flex-direction:column;vertical-align:top;margin:0 .6rem 0 0;max-width:100%}}
.cee-cite .cee-chip{{margin-right:0;align-self:flex-start}}
.cee-cite-src{{font-size:.78rem;color:{MUTED};margin:.25rem 0 0 .4rem;max-width:26rem}}
.cee-tier{{font-family:'JetBrains Mono',monospace;font-size:.7rem;letter-spacing:.04em;text-transform:uppercase;
  padding:.1rem .5rem;border-radius:999px;font-weight:700;white-space:nowrap}}
.cee-flag{{font-family:'JetBrains Mono',monospace;font-size:.72rem;color:#9A3412;background:#FFEDD5;padding:.1rem .45rem;border-radius:4px}}
.cee-box{{border-radius:12px;padding:.85rem 1.1rem;margin:.7rem 0}}
.cee-box b.l{{font-family:'JetBrains Mono',monospace;font-size:.8rem;letter-spacing:.06em}}
.cee-caveat{{background:#FFF7ED;border-left:4px solid {ORANGE};color:#7C2D12}}
.cee-gap{{background:{SURFACE};border:1.5px dashed {INK};color:{INK}}}
.cee-coverage{{background:{SURFACE};border-left:4px solid {LINE};color:{INK};font-size:.9rem}}
.cee-behavior{{display:flex;align-items:baseline;gap:.7rem;margin-top:1.2rem}}
.cee-behavior h2 a{{display:none}} .cee-behavior h2{{width:auto !important;font-family:'Space Grotesk',sans-serif;font-weight:700;color:{INK};padding:0 !important;margin:0}}
.cee-behavior .code{{font-family:'JetBrains Mono',monospace;font-size:.72rem;color:{INK};border:1px solid {INK};padding:.05rem .4rem;border-radius:4px}}
.cee-meta{{font-family:'JetBrains Mono',monospace;font-size:.78rem;color:{MUTED};line-height:1.7}}
.cee-passage{{background:{SURFACE};border:1px solid {LINE};border-left:4px solid {LIME};border-radius:12px;
  padding:1rem 1.2rem;white-space:pre-wrap;color:{INK};font-size:.95rem;line-height:1.6}}
.cee-ctx{{background:{SUNKEN};border:1px solid {LINE};border-radius:12px;padding:.8rem 1.1rem;margin:.45rem 0;
  white-space:pre-wrap;color:{MUTED};font-size:.88rem;line-height:1.55}}
.cee-ctx.cited{{background:{SURFACE};border:1px solid {LINE};border-left:4px solid {LIME};color:{INK};font-size:.95rem;line-height:1.6;padding:1rem 1.2rem}}
.cee-ctx .tag{{display:block;font-family:'JetBrains Mono',monospace;font-size:.7rem;letter-spacing:.08em;color:{MUTED};margin-bottom:.35rem;white-space:normal}}
.cee-ctx.cited .tag{{color:{INK};font-weight:700}}
.cee-cell{{font-family:'JetBrains Mono',monospace;font-size:.78rem;border-radius:8px;padding:.5rem .7rem;display:inline-block;min-width:8.5rem;margin:.2rem}}
.cee-cell.covered{{background:{INK};color:{LIME}}}
.cee-cell.thin{{background:#FFEDD5;color:#9A3412;border:1px solid #FDBA74}}
.cee-cell.empty{{background:{SURFACE};color:{MUTED};border:1.5px dashed {MUTED}}}
.cee-grid{{border-collapse:separate;border-spacing:.3rem;width:100%}}
.cee-grid th{{font-family:'JetBrains Mono',monospace;font-size:.72rem;letter-spacing:.06em;color:{MUTED};text-align:left;font-weight:600;padding:.2rem .3rem}}
.cee-grid td{{vertical-align:top;padding:0}}
.cee-grid .cee-cell{{display:block;min-width:0;margin:0;padding:.45rem .5rem;font-size:.68rem;line-height:1.4;white-space:nowrap}}
.cee-gridwrap{{overflow-x:auto}}
.cee-grid .rowlbl{{font-family:'Space Grotesk',sans-serif;font-weight:700;color:{INK};padding:.4rem .3rem;white-space:nowrap}}
.cee-grid .rowlbl small{{display:block;font-family:'JetBrains Mono',monospace;font-weight:400;font-size:.68rem;color:{MUTED};white-space:normal}}
.cee-grid .na{{display:block;color:{MUTED};font-size:.68rem;padding:.5rem .5rem;white-space:nowrap}}
.cee-empty{{border:1.5px dashed {LINE};border-radius:12px;padding:1.4rem;color:{MUTED};text-align:center}}
.cee-footer{{margin-top:3rem;padding-top:.8rem;border-top:1px solid {LINE};display:flex;justify-content:space-between;
  font-family:'JetBrains Mono',monospace;font-size:.75rem;color:{MUTED};letter-spacing:.04em}}
.cee-sample{{background:{LIME};color:{INK};font-family:'JetBrains Mono',monospace;font-weight:700;font-size:.78rem;
  letter-spacing:.08em;padding:.35rem .7rem;border-radius:6px;display:inline-block}}
[class*="st-key-placeholder"]{{background:{SUNKEN};border:1.5px dashed #A8A29E;border-radius:12px;padding:.8rem 1rem;cursor:not-allowed}}
[class*="st-key-placeholder"] *{{pointer-events:none}}
[class*="st-key-placeholder"] input,[class*="st-key-placeholder"] button,[class*="st-key-placeholder"] [data-baseweb="select"] > div{{background:{SUNKEN} !important;color:{MUTED} !important}}
[class*="st-key-placeholder"] label,[class*="st-key-placeholder"] label p{{color:{MUTED} !important;opacity:1 !important}}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p,[data-testid="stCaptionContainer"] a{{color:{MUTED} !important;opacity:1 !important}}
.cee-soon{{font-family:'JetBrains Mono',monospace;font-size:.75rem;letter-spacing:.06em;color:{MUTED}}}
.cee-claim:target{{animation:cee-flash 2s ease-out;border-color:{ORANGE}}}
@keyframes cee-flash{{from{{background:{LIME}}}to{{background:{SURFACE}}}}}
.cee-answer{{color:{INK};font-size:1.02rem;line-height:1.75;margin:.6rem 0 .9rem}}
.cee-answer p{{margin:0}} .cee-answer ol{{margin:0;padding-left:1.4rem}} .cee-answer li{{margin:.15rem 0 .55rem}}
.cee-answer .why{{display:block;color:{MUTED};font-size:.92rem}}
.cee-answer .cee-cite{{vertical-align:baseline}} .cee-answer .cee-flag{{font-size:.68rem}}
.cee-fn{{font-family:'JetBrains Mono',monospace;font-size:.7rem;font-weight:700;margin-left:.1rem}}
.cee-fn a{{color:{ORANGE} !important;text-decoration:none !important;padding:0 .05rem}}
.cee-fn a:hover{{background:{LIME};color:{INK} !important}}
.cee-fade{{animation:cee-fade .45s ease-out both}}
@keyframes cee-fade{{from{{opacity:0;transform:translateY(4px)}}to{{opacity:1;transform:none}}}}
@media (prefers-reduced-motion:reduce){{.cee-fade,.cee-claim:target{{animation:none}}}}
.cee-trace{{font-family:'JetBrains Mono',monospace;font-size:.8rem;line-height:1.9;color:{INK}}}
.cee-trace .m{{display:inline-block;width:1.5rem;font-weight:700}}
.cee-trace .running .m{{color:{ORANGE}}} .cee-trace .done .m{{color:#3F6212}}
.st-key-cee-demo{{margin-top:1.4rem;padding-top:.8rem;border-top:1px solid {LINE};opacity:.55}}
/* #303: hide the combo box's "Add: <typed text>" row (Streamlit 1.64 key __creatable__, always the last 40 px row)
   and the whole list when it is the only row; Enter still commits the typed text (Streamlit's own key handler) */
[data-testid="stSelectboxVirtualDropdown"] [role="presentation"]:has(> [data-key="__creatable__"]){{display:none}}
[data-testid="stSelectboxVirtualDropdown"] [role="listbox"] > [role="presentation"]:has([data-key="__creatable__"]){{margin-bottom:-40px}}
[data-testid="stSelectboxVirtualDropdown"]:has([data-key="__creatable__"][aria-posinset="1"]){{display:none}}
.st-key-cee-demo-js,.st-key-cee-swipe-js{{display:none}}
.st-key-cee-demo:hover{{opacity:1}} .st-key-cee-demo label p{{font-size:.72rem !important;color:{MUTED} !important}}
.st-key-cee-demo-answer{{color:{INK};font-size:1.02rem;line-height:1.7;margin:.4rem 0 .9rem}}
.st-key-cee-demo-answer h3{{font-size:1.02rem;font-weight:700;margin:1rem 0 .3rem;padding:0}}
.st-key-cee-demo-answer ul{{margin:.2rem 0 .4rem}} .st-key-cee-demo-answer li{{margin:.1rem 0 .3rem}}
@media (max-width:640px){{
  .cee-chip{{border-radius:12px;padding:.25rem .35rem .25rem .65rem}}
  .cee-tier{{white-space:normal}}
  .cee-claim .lbl{{letter-spacing:.04em}}
}}
.cee-trace .skipped{{color:{MUTED}}} .cee-trace .failed{{color:#B91C1C;font-weight:700}} .cee-trace .stopped{{color:#92400E;font-weight:700}}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


# On a touch screen a left swipe that starts on the open sidebar closes it (it opens only from the top-left button).
# Delegated listeners on the document, so they survive reruns; added once per window.
SWIPE_JS = """<script>
(() => { if (window.__ceeSwipe) return; window.__ceeSwipe = true;
  let x0 = null, y0 = 0;
  document.addEventListener('touchstart', (ev) => {
    const sb = ev.target.closest && ev.target.closest('[data-testid="stSidebar"]');
    const open = sb && sb.getAttribute('aria-expanded') === 'true' && ev.touches.length === 1;
    x0 = open ? ev.touches[0].clientX : null; y0 = ev.touches[0].clientY;
  }, {passive: true});
  document.addEventListener('touchend', (ev) => {
    if (x0 === null) return;
    const t = ev.changedTouches[0], dx = t.clientX - x0, dy = t.clientY - y0; x0 = null;
    if (dx > -60 || Math.abs(dx) < 1.5 * Math.abs(dy)) return;
    const b = document.querySelector('[data-testid="stSidebarCollapseButton"] button, '
                                     + '[data-testid="stSidebar"] [data-testid="stBaseButton-headerNoPadding"]');
    if (b) b.click();
  }, {passive: true});
})();
</script>"""


def inject_js() -> None:
    with st.container(key="cee-swipe-js"):   # hidden by CSS; the script only
        st.html(SWIPE_JS, unsafe_allow_javascript=True)


def _html(s: str, where=None) -> None:
    # One raw-HTML line: a blank line in stored text would end the HTML block and let Markdown
    # parse the rest ("$407 million to $4.7 billion" became LaTeX, #99). Entities keep the text.
    (where or st).markdown(s.replace("$", "&#36;").replace("\n", "&#10;"), unsafe_allow_html=True)


def tier_badge_html(tier: int | None) -> str:
    label = TIER_LABELS.get(tier, "tier unknown") if tier else "tier unknown"
    bg, fg = TIER_COLORS.get(tier, (SUNKEN, INK))
    prefix = f"T{tier} · " if tier else ""
    return f'<span class="cee-tier" style="background:{bg};color:{fg}">{prefix}{escape(label)}</span>'


def citation_chip_html(chunk_id: str, tier: int | None, link: bool = True, label: str = "") -> str:
    """The link text is exactly the chunk_id (scripts/verify_cee.py reads it).

    label is this citation's own source label; it sits under the chip so each citation says
    where it comes from. A citation that is not in the retrieved set gets link=False.
    """
    cid = escape(chunk_id)
    target = (f'<a href="?chunk={quote(chunk_id)}" target="_blank">{cid}</a>' if link
              else f'<span class="id">{cid}</span>')
    chip = f'<span class="cee-chip">{target}{tier_badge_html(tier)}</span>'
    return f'<span class="cee-cite">{chip}<span class="cee-cite-src">{escape(label)}</span></span>' if label else chip


def ticker(items: list[str]) -> None:
    row = "".join(f"<span>{escape(t)}</span><span class='sep'>&middot;</span>" for t in items)
    _html(f'<div class="cee-ticker"><div class="track">{row}<span aria-hidden="true">{row}</span></div></div>')


def eyebrow(text: str) -> None:
    _html(f'<div class="cee-eyebrow">{escape(text)}</div>')


def hero(before: str, accent: str, after: str) -> None:
    _html(f'<div class="cee-hero">{escape(before)} <em>{escape(accent)}</em> {escape(after)}</div>')


def snapshot_card(snapshot: str, stats: list[tuple[str, str]]) -> None:
    row = "".join(f"<div><span class='k'>{escape(k)}</span><b>{escape(v)}</b></div>" for k, v in stats)
    _html(f'<div class="cee-card"><div class="k">CORPUS SNAPSHOT</div><div class="v">{escape(snapshot)}</div>'
          f'<div class="row">{row}</div></div>')


# #247: plain labels for the reduce step's flags (older flags keep their names, as before).
FLAG_TEXT = {"outside_matrix": "cited outside the evidence matrix",
             "computed": "computed by code from cited inputs",
             "why_line_missing": "no why-it-might-matter line",
             "adjacent_is_fact": "an asked figure shown as adjacent",
             "claim_from_adjacent": "a different quantity shown as a claim",
             # #247 part 2
             "code_computability": "written by code: computable or not, with the population sources",
             "why_line_removed": "why-line removed (not a recency item)",
             "why_line_restated": "why-line replaced: it restated the item"}


def behavior_header(text: str, code: str) -> None:
    """A real heading: the verify driver finds it by role and name."""
    _html(f'<div class="cee-behavior"><h2>{escape(text)}</h2><span class="code">{escape(code)}</span></div>')


def claim_card(n: int, text: str, chips: list[tuple], source_label: str = "",
               flags: list[str] | None = None, label: str = "", note: str = "", link: bool = True,
               anchor: bool = False) -> None:
    """chips: (chunk_id, tier) or (chunk_id, tier, source_label, linkable) per citation.
    anchor (#291): the card gets id="cee-ev-<n>", the target of the answer's footnote [n]."""
    chip_html = "".join(citation_chip_html(c[0], c[1], link and (c[3] if len(c) > 3 else True),
                                           c[2] if len(c) > 2 else "") for c in chips)
    flag_html = "".join(f' <span class="cee-flag">{escape(FLAG_TEXT.get(f, f))}</span>' for f in flags or [])
    top = f'<div class="lbl">{escape(label)}</div>' if label else ""
    src = f'<div class="src">{escape(source_label)}</div>' if source_label else ""
    extra = f'<div class="src"><b>Differs because:</b> {escape(note)}</div>' if note else ""
    ident = f' id="{EVIDENCE_ANCHOR}{n}"' if anchor else ""
    _html(f'<div class="cee-claim"{ident}>{top}<span class="n">{n:02d}</span>{escape(text)}{flag_html}'
          f'<div>{chip_html}</div>{src}{extra}</div>')


EVIDENCE_ANCHOR = "cee-ev-"   # #291: evidence card n is <div id="cee-ev-n">; footnote [n] links to #cee-ev-n


def footnotes_html(numbers: list[int]) -> str:
    """#291: superscript [n] links to the evidence cards (a click scrolls there; the card flashes via :target)."""
    links = "".join(f'<a href="#{EVIDENCE_ANCHOR}{n}" title="Evidence card {n}">[{n}]</a>' for n in numbers)
    return f'<sup class="cee-fn">{links}</sup>' if links else ""


def answer_html(items: list[dict], as_list: bool, fade_from: int | None = 0, block_fade: bool = False) -> str:
    """#291: the answer's claims as one paragraph (a sentence per claim) or, for a window / recency answer, a
    numbered list (an item per claim, its why-line on its own line). Each item: text, footnotes (card numbers),
    unlinked (chunk ids outside the retrieved set: a flagged chip, no link), flags. Items from fade_from on fade
    in (None: none do); block_fade fades the whole block in (a final answer with no streamed claims before it)."""
    from cee.answer.prompt import WHY_LINE
    parts = []
    for k, it in enumerate(items):
        text = " ".join(str(it["text"]).split())
        body, why = (text.split(WHY_LINE, 1) + [""])[:2] if as_list else (text, "")
        unlinked = "".join(" " + citation_chip_html(cid, None, False, "not in the retrieved set")
                           for cid in it.get("unlinked") or [])
        flags = "".join(f' <span class="cee-flag">{escape(FLAG_TEXT.get(f, f))}</span>' for f in it.get("flags") or [])
        why_html = f'<span class="why">{escape(WHY_LINE + why.strip())}</span>' if as_list and why.strip() else ""
        fade = " cee-fade" if fade_from is not None and k >= fade_from else ""
        inner = f'{escape(body.strip())}{footnotes_html(it.get("footnotes") or [])}{unlinked}{flags}{why_html}'
        parts.append(f'<li class="cee-sent{fade}">{inner}</li>' if as_list
                     else f'<span class="cee-sent{fade}">{inner}</span>')
    cls = "cee-answer cee-fade" if block_fade else "cee-answer"
    if as_list:
        return f'<div class="{cls}"><ol>{"".join(parts)}</ol></div>'
    return f'<div class="{cls}"><p>{" ".join(parts)}</p></div>'


def answer_block(items: list[dict], as_list: bool, fade_from: int | None = 0, block_fade: bool = False) -> None:
    _html(answer_html(items, as_list, fade_from, block_fade))


def computability_html(item: dict) -> str:
    """#292 v8: a code-written computability statement (COMPUTED / NOT_COMPUTED, inputs and population sources cited)
    as a box next to the caveats, with footnotes into the evidence list like an answer sentence."""
    unlinked = "".join(" " + citation_chip_html(cid, None, False, "not in the retrieved set")
                       for cid in item.get("unlinked") or [])
    flags = "".join(f' <span class="cee-flag">{escape(FLAG_TEXT.get(f, f))}</span>' for f in item.get("flags") or []
                    if f != "code_computability")
    text = escape(" ".join(str(item["text"]).split()))
    return (f'<div class="cee-box cee-caveat cee-computability"><b class="l">Computability:</b> {text}'
            f'{footnotes_html(item.get("footnotes") or [])}{unlinked}{flags}</div>')


def computability_box(item: dict) -> None:
    _html(computability_html(item))


def caveat_box(text: str) -> None:
    """Always expanded: never inside an expander, tab or tooltip."""
    _html(f'<div class="cee-box cee-caveat"><b class="l">Caveat:</b> {escape(text)}</div>')


def withheld_box(notice: str) -> None:
    """Always expanded. Shown in place of a claim kept back by ground rule 6 (#118); the claim's
    own text is never rendered."""
    _html(f'<div class="cee-box cee-caveat"><b class="l">Withheld:</b> {escape(notice)}</div>')


def coverage_box(note: str) -> None:
    """Always expanded. The text starts with 'Coverage:' (scripts/verify_cee.py reads it)."""
    _html(f'<div class="cee-box cee-coverage">{escape(note)}</div>')


def gap_box(what: str, suggested_source: str = "", flags: list[str] | None = None) -> None:
    """Always expanded. Starts with 'Gap:' (scripts/verify_cee.py reads it). Code flags (#215:
    part_gap, uncited_cell) show as chips, like claim flags."""
    fill = f"<br><b>Would be filled by:</b> {escape(suggested_source)}" if suggested_source else ""
    flag_html = "".join(f' <span class="cee-flag">{escape(FLAG_TEXT.get(f, f))}</span>' for f in flags or [])
    _html(f'<div class="cee-box cee-gap"><b class="l">Gap:</b> {escape(what)}{flag_html}{fill}</div>')


def source_header(title: str, tier: int | None, meta: list[str]) -> None:
    _html(f'<div class="cee-eyebrow">Stored source</div>'
          f'<div class="cee-behavior"><h2>{escape(title)}</h2>{tier_badge_html(tier)}</div>'
          f'<div class="cee-meta">{" &nbsp;|&nbsp; ".join(escape(m) for m in meta)}</div>')


def passage(text: str) -> None:
    _html(f'<div class="cee-passage">{escape(text)}</div>')


def context_passages(items: list[dict]) -> None:
    """The cited chunk and its neighbours in the same section, in reading order.

    items: dicts with chunk_id, text, page (or None) and cited (True for exactly one). The cited
    chunk is the white card with a lime rule and a CITED tag; neighbours are sunken and muted.
    """
    for it in items:
        cited = bool(it["cited"])
        tag = ("CITED PASSAGE" if cited else "NEIGHBOURING PASSAGE") + f" · {it['chunk_id']}" \
              + (f" · page {it['page']}" if it.get("page") else "")
        _html(f'<div class="cee-ctx{" cited" if cited else ""}"><span class="tag">{escape(tag)}</span>'
              f'{escape(it["text"])}</div>')


def pdf_page(png: bytes, page: int, total: int) -> None:
    """One rendered PDF page. The caption is the page number the chunk was stored with."""
    st.image(png, caption=f"Page {page} of {total} of the stored PDF", width="stretch")


def coverage_cell_html(state: str, text: str) -> str:
    """state: covered | thin | empty. The state word is always part of the text; \\n in text is a line break."""
    body = escape(text).replace("\n", "<br>")
    return f'<span class="cee-cell {state}">{escape(state.upper())}<br>{body}</span>'


def coverage_cell(state: str, text: str) -> None:
    _html(coverage_cell_html(state, text))


TRACE_MARKS = {"running": "…", "done": "✓", "skipped": "–", "failed": "✗", "stopped": "■"}   # #277: stopped


def trace_lines(steps: list[tuple[str, str]], where=None) -> None:
    """One line per pipeline stage: (state, text). The mark is a second cue; the text says it all."""
    rows = "".join(f'<div class="{escape(state)}"><span class="m">{TRACE_MARKS.get(state, "·")}</span>'
                   f'{escape(text)}</div>' for state, text in steps)
    _html(f'<div class="cee-trace">{rows}</div>', where)


def coverage_grid(columns: list[str], rows: list[tuple[str, str, list[tuple[str, str] | None]]]) -> None:
    """rows: (label, note, cells) with one (state, text) per column, or None where the source
    registry does not expect that document type for the row."""
    head = "".join(f"<th>{escape(c)}</th>" for c in columns)
    body = ""
    for label, note, cells in rows:
        sub = f"<small>{escape(note)}</small>" if note else ""
        tds = "".join(f'<td>{coverage_cell_html(*c)}</td>' if c else '<td><span class="na">not tracked</span></td>'
                      for c in cells)
        body += f'<tr><th class="rowlbl" scope="row">{escape(label)}{sub}</th>{tds}</tr>'
    _html(f'<div class="cee-gridwrap"><table class="cee-grid"><thead><tr><th></th>{head}</tr></thead>'
          f'<tbody>{body}</tbody></table></div>')


def empty_state(text: str) -> None:
    _html(f'<div class="cee-empty">{escape(text)}</div>')


def sample_banner() -> None:
    _html('<span class="cee-sample">SAMPLE, NOT FROM THE CORPUS</span>')


def placeholder(key: str, issue: int | str, title: str):
    """A disabled area that a later issue fills. Returns the container; put only disabled widgets in it."""
    box = st.container(key=f"placeholder-{key}")
    box.markdown(f'<div class="cee-soon">{escape(title.upper())} · Coming soon (#{issue})</div>',
                 unsafe_allow_html=True)
    return box


@st.cache_data(ttl=60, show_spinner=False)
def corpus_stats() -> dict:
    from cee.db import connect
    with connect() as c:
        snap = c.execute("SELECT obj_description('public.documents'::regclass) AS s").fetchone()["s"]
        # "Latest filing" counts only source-dated documents: an undated page's date is its download (ADR-007 T-09)
        d = c.execute("SELECT count(*) n, count(DISTINCT entity_id) e, "
                      "max(published_at) FILTER (WHERE date_basis = 'source') latest FROM documents").fetchone()
        k = c.execute("SELECT count(*) n FROM chunks").fetchone()["n"]
    return {"snapshot": snap or "none (built locally)", "docs": d["n"], "firms": d["e"],
            "latest": str(d["latest"] or "none"), "chunks": k}


def footer() -> None:
    s = corpus_stats()
    _html(f'<div class="cee-footer"><span>SNAPSHOT {escape(s["snapshot"])}</span>'
          f'<span>COMPETITIVE EVIDENCE ENGINE · EVIDENCE ONLY</span></div>')
