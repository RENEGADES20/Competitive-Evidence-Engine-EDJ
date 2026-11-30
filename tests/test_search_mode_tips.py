"""Search mode on main: locked switch, one-sentence "?" tooltip per option (no long caption)."""
from cee.app.views.ask_page import MODE_LABELS, MODE_TIPS, mode_tips_css


def test_one_short_tip_per_option():
    assert set(MODE_TIPS) == set(MODE_LABELS)
    for tip in MODE_TIPS.values():
        assert tip.count(".") <= 2 and len(tip) <= 110


def test_tips_css_targets_each_option_in_order():
    css = mode_tips_css(["first tip", 'say "hi"'])
    assert ':nth-of-type(1):hover::before{content:"first tip"}' in css
    assert ":nth-of-type(2):hover::before{content:\"say 'hi'\"}" in css
    assert 'content:"?"' in css
