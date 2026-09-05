import pytest
from app import _append_context, MAX_CONTEXT_LENGTH


def reference_append(existing: str, entry: str) -> str:
    """Reference implementation: old contract, join + strip + tail-slice."""
    return (existing + "\n" + entry).strip()[-MAX_CONTEXT_LENGTH:]


def test_append_context_stays_within_max_length():
    result = _append_context("", "x" * 100)
    assert len(result) <= MAX_CONTEXT_LENGTH


def test_append_context_keeps_tail_of_long_window():
    long_existing = "a" * (MAX_CONTEXT_LENGTH * 3)
    result = _append_context(long_existing, "NEW_ENTRY")
    assert result.endswith("NEW_ENTRY")
    assert len(result) <= MAX_CONTEXT_LENGTH


def test_append_context_contract_never_regresses():
    """New implementation must be byte-identical to the old contract in all shapes."""
    cases = [
        ("", "hello"),
        ("hello", "world"),
        ("  lead_1: xyz  ", "  ask a question  "),
        ("a" * 100, "b" * 3000),
        ("a" * MAX_CONTEXT_LENGTH, "b" * 50),
        ("a" * 5000, "b" * 5000),
        (" " * 2100 + "a" * 2000, "b" * 10),
        ("a" * 2050 + "  " + "b", "c" * 5),
        ("x" * 2049, ""),
        ("\n\n", "\n\n"),
        ("   \n\n  ", "   "),
        # Window starts exactly where an over-length context was truncated: the
        # head char of the tail window is whitespace and must NOT be stripped.
        ("a" + " " + "b" * (MAX_CONTEXT_LENGTH - 1), ""),
        ("5" * 953 + " " + "b" * 1096, " "),
        ("x" * 2050, "\t\n"),
    ]
    for existing, entry in cases:
        assert _append_context(existing, entry) == reference_append(existing, entry)


def test_append_context_output_feedable_and_bound_holds_after_many_turns():
    """Simulated long-running conversation: window stays bounded every turn."""
    ctx = ""
    for i in range(200):
        ctx = _append_context(ctx, f"Lead there: turn number {i} " + "y" * 40)
        assert len(ctx) <= MAX_CONTEXT_LENGTH
    assert _append_context(ctx, "final check") == reference_append(ctx, "final check")
