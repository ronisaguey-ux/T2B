"""Compaction follows the MODEL'S window, not a flat turn count.

Owner: *"for all working agents ... have them autocompact at 30% context"* and *"also u can
build the same thing for t2b"*.

★ THE BUG THIS REPLACES was `history[-12:]` — a fixed count with no relationship to what the
model can hold. The test that catches it is that the SAME 12 messages must survive on a large
window and be trimmed on a small one; a flat count gives the same answer for both and would
pass a naive "does it trim?" check.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import context_budget as C  # noqa: E402


def main() -> int:
    ok = True

    print("\n  --- the budget comes from the MODEL, not a constant ---")
    small = C.compact_budget_tokens("deepseek/deepseek-chat")
    big = C.compact_budget_tokens("deepseek/deepseek-v4.1-flash")
    print(f"    deepseek-chat        -> {small:,} tokens")
    print(f"    deepseek-v4.1-flash  -> {big:,} tokens")
    if big > small * 10:
        print("    PASS — a larger window yields a larger budget.")
    else:
        print("    FAIL — the budget does not track the window.")
        ok = False

    print("\n  --- 30% share is actually applied ---")
    win = C.context_window("deepseek/deepseek-chat")
    if abs(small / win - 0.30) < 0.01:
        print(f"    PASS — {small:,} is 30% of {win:,}.")
    else:
        print(f"    FAIL — {small:,} is not 30% of {win:,}.")
        ok = False

    print("\n  --- the SAME messages behave differently per model ---")
    medium = [{"role": "user", "content": "z" * 20_000} for _ in range(12)]
    kept_small = C.compact_history(medium, model="deepseek/deepseek-chat")
    kept_big = C.compact_history(medium, model="deepseek/deepseek-v4.1-flash")
    print(f"    12 large turns, small window -> kept {len(kept_small)}")
    print(f"    12 large turns, large window -> kept {len(kept_big)}")
    if len(kept_small) < len(kept_big):
        print("    PASS — the model decides, which a flat count could not.")
    else:
        print("    FAIL — both models kept the same number: the count is still flat.")
        ok = False

    print("\n  --- the newest message is never dropped ---")
    for model in ("deepseek/deepseek-chat", "deepseek/deepseek-v4.1-flash"):
        kept = C.compact_history(medium, model=model)
        if kept and kept[-1] is medium[-1]:
            print(f"    PASS — {model.split('/')[-1]} keeps the last message.")
        else:
            print(f"    FAIL — {model} dropped the newest message.")
            ok = False

    print("\n  --- an unknown model falls back to the SMALLEST window ---")
    unknown = C.context_window("some-model-nobody-has-heard-of")
    if unknown == C.context_window(None) == 64_000:
        print("    PASS — compacting early is recoverable; overrunning is not.")
    else:
        print(f"    FAIL — unknown model resolved to {unknown}.")
        ok = False

    print("\n  --- a short conversation is left alone ---")
    short = [{"role": "user", "content": "hello"} for _ in range(6)]
    kept_short = C.compact_history(short, model="deepseek/deepseek-chat")
    if len(kept_short) == 6:
        print("    PASS — nothing was trimmed unnecessarily.")
    else:
        print(f"    FAIL — {len(kept_short)} of 6 kept.")
        ok = False

    print("\n  " + ("ALL CLAIMS HOLD" if ok else "SOMETHING FAILED"))
    return 0 if ok else 1


def test_context_budget():
    """Compaction is driven by the model's window."""
    assert main() == 0


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q", "--tb=short", "-p", "no:cacheprovider"]))
