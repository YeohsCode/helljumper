"""Text protocol checks only; these inputs are not inference results."""

import pytest

from helljumper.models.page_policy import confirmed_change


def test_comparison_protocol_rejects_unavailable_judgments():
    assert confirmed_change("YES. The visible amount changed.")
    assert not confirmed_change("</Response> NO, only the cursor moved.")
    for text in ("", "Silence", "The page probably changed", "YESterday"):
        with pytest.raises(RuntimeError, match="comparison unavailable"):
            confirmed_change(text)
