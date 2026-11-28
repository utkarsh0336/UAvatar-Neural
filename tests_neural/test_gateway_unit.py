"""Unit tests for pure gateway helpers (no services needed): python -m pytest tests_neural/test_gateway_unit.py -q"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nancy_gateway"))
import gateway as g  # noqa: E402

MD = "Here are tips:\n1. **Set a consistent** time\n- Avoid `caffeine`\n## Summary\nSleep well."


def test_plain_text_strips_markdown():
    out = g.plain_text(MD, final=True)
    for mark in ("**", "`", "## ", "\n- "):
        assert mark not in out
    assert "Set a consistent time" in out and "Summary" in out


def test_plain_text_streaming_is_prefix_monotonic():
    outs = [g.plain_text(MD[:i]) for i in range(1, len(MD) + 1)] + [g.plain_text(MD, final=True)]
    for a, b in zip(outs, outs[1:]):
        assert b.startswith(a), (a, b)


def test_split_first_clause():
    long = "A healthy sleep routine is built on consistency, so try to go to bed at the same time every day."
    assert g.split_first_clause(long) == ["A healthy sleep routine is built on consistency,",
                                          "so try to go to bed at the same time every day."]
    assert g.split_first_clause("Hello I am Nancy.") == ["Hello I am Nancy."]
    assert g.split_first_clause("") == []
