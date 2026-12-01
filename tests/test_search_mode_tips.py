"""Search mode on main: locked switch, one-sentence "?" tooltip per option (no long caption)."""
from cee.app.views.ask_page import MODE_LABELS, MODE_TIPS, mode_tips_css


def test_one_short_tip_per_option():
    assert set(MODE_TIPS) == set(MODE_LABELS)
    for tip in MODE_TIPS.values():
        assert tip.count(".") <= 2 and len(tip) <= 130


def test_tips_css_targets_each_option_in_order():
    css = mode_tips_css(["first tip", 'say "hi"'])
    assert ':nth-child(1) [data-testid="stRadioOption"]:hover::before{content:"first tip"}' in css
    assert ":nth-child(2) [data-testid=\"stRadioOption\"]:hover::before{content:\"say 'hi'\"}" in css
    assert 'content:"?"' in css
    assert "pointer-events:none" in css   # a tip over the next option must not keep its own option hovered


def test_the_two_tips_differ_and_smart_search_says_what_it_adds():
    exact, smart = MODE_TIPS["fts"], [t for k, t in MODE_TIPS.items() if k != "fts"][0]
    assert exact != smart and "meaning" in smart and "model" in smart
    assert "nth-of-type" not in mode_tips_css(list(MODE_TIPS.values()))   # each option has its own wrapper
