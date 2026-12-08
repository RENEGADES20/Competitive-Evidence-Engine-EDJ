"""Architecture page (#270): one source of module text for the page and the README diagram."""
import re
from pathlib import Path

from cee.app import architecture as A
from cee.app.views import architecture_page as page

REPO = Path(__file__).resolve().parents[1]
NODE = re.compile(r'\b([A-Za-z]\w*)\s*(?:\[\(|\(\[|\[|\(|\{)"([^"]*)"')


def mermaid_nodes(md: Path, heading: str) -> dict[str, str]:
    text = md.read_text(encoding="utf-8")
    section = text[text.index(heading):]
    block = section[section.index("```mermaid"):]
    block = block[:block.index("```", 3)]
    groups = set(re.findall(r"subgraph\s+(\w+)", block))
    return {i: t for i, t in NODE.findall(block)
            if i not in groups and not re.fullmatch(r"k\d", i)}   # subgraph titles; k1..k4: the legend


def test_modules_are_complete_and_unique():
    ids = [m.id for m in A.MODULES]
    assert len(ids) == len(set(ids))
    for m in A.MODULES:
        assert m.kind in A.KINDS and m.stage in ("offline", "online")
        assert all(getattr(m, f).strip() for f in ("label", "sub", "does", "who", "rule")), m.id
        assert '"' not in m.node_text   # quoted mermaid labels
    known = set(ids)
    assert all(a in known and b in known for a, b in A.EDGES)
    assert set(page.PLACE) == known   # every module has a place on the page's diagram


def test_readme_diagram_matches_the_module_list():
    assert mermaid_nodes(REPO / "README.md", "## How it works") == {m.id: m.node_text for m in A.MODULES}


def test_architecture_doc_diagram_matches_the_module_list():
    assert mermaid_nodes(REPO / "docs/ARCHITECTURE.md", "## Pipeline") == {m.id: m.node_text for m in A.MODULES}


def test_page_html_holds_every_module_and_no_script_or_network():
    for dark in (False, True):
        html = page.page_html(dark) + page.list_html()
        assert "<script" not in html.lower() and "http" not in html.lower()
        assert html.count('tabindex="0"') == len(A.MODULES)
        for m in A.MODULES:
            assert f'id="node-{m.id}"' in html and f'id="tip-{m.id}"' in html and f'id="item-{m.id}"' in html
            assert m.label in html
            assert page.escape(m.rule) in html and page.escape(m.does) in html
        assert page.escape(A.PRINCIPLE) in html


def test_no_firm_figures_on_the_page():
    html = re.sub(r"<style>.*?</style>", "", page.page_html() + page.list_html(), flags=re.S)
    text = re.sub(r"<[^>]+>", " ", html)   # the visible text only
    assert not re.search(r"\$\s?\d|\d[\d,]*\s?(billion|million|advisors|%)", text, re.I)


def test_nav_has_architecture_and_no_design_page():
    app = (REPO / "src/cee/app/streamlit_app.py").read_text(encoding="utf-8")
    assert 'title="Architecture", url_path="architecture"' in app
    assert "design_page" not in app and 'title="Design"' not in app
    assert not (REPO / "src/cee/app/views/design_page.py").exists()
    for folder in ("src", "tests", "scripts"):
        for f in (REPO / folder).rglob("*.py"):
            if f.name != Path(__file__).name:
                assert "design_page" not in f.read_text(encoding="utf-8"), f


def test_phone_layout_stacks_the_boxes():
    """Touch phones only (no hover, up to PHONE_W): one column, a stage title on each stage's first box, no connector
    after each stage's last box; the rules come last so they win over the canvas rules. A desktop window of any width
    keeps the canvas (no container or width-only query)."""
    html = page.page_html()
    style = html.split("</style>")[0]
    query = f"@media (hover:none) and (pointer:coarse) and (max-width:{page.PHONE_W}px)"
    assert query in style and "@container (max-width:5" not in style
    assert style.rstrip().endswith("}"), "the phone block closes"
    assert style.index(query) > style.index(".arch-list p{")
    for col, rows, title in page.GROUPS:
        first = next(m for m, (c, r) in page.PLACE.items() if c == col and r == 0)
        last = next(m for m, (c, r) in page.PLACE.items() if c == col and r == rows - 1)
        assert re.search(rf'id="node-{first}"[^>]*data-group="{re.escape(title.upper())}"', html)
        assert re.search(rf'class="arch-node [^"]*\blast\b[^"]*" id="node-{last}"', html)


def test_a_tap_toggles_the_explanation_without_script():
    """Each box is a label around a hidden checkbox; on phones the explanation shows while it is checked, so a
    second tap closes it."""
    html = page.page_html()
    assert html.count('<input type="checkbox" class="arch-tog"') == len(A.MODULES)
    assert ".arch-node:has(.arch-tog:checked) .arch-tip{display:block}" in html
    assert "<script" not in html


def test_render_always_uses_the_light_tokens(monkeypatch):
    """The theme is pinned to light; st.context.theme.type follows the device (dark on a phone in dark mode), which
    drew light text on the light page."""
    shown = []
    monkeypatch.setattr(page.st, "html", lambda h, **k: shown.append(h))
    for name in ("title", "caption", "markdown"):
        monkeypatch.setattr(page.st, name, lambda *a, **k: None)
    monkeypatch.setattr(page.ui, "eyebrow", lambda *a, **k: None)
    page.render()
    assert shown and all(page.LIGHT["ink"] in h and page.DARK["surface"] not in h for h in shown)


def test_root_disables_ios_text_inflation():
    from cee.app import components as ui
    assert "html{-webkit-text-size-adjust:100%" in ui.CSS.replace("{{", "{")
