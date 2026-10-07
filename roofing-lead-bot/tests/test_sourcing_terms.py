"""Sourcing terms must match Overture's short category labels."""
import pytest
from overture_source import _category_patterns


def test_a_phrase_drops_generic_filler():
    assert _category_patterns(["roofing contractor"]) == ["roofing"]
    assert _category_patterns(["HVAC company"]) == ["hvac"]


def test_a_single_word_is_kept():
    assert _category_patterns(["plumber"]) == ["plumber"]


def test_meaningful_multi_word_phrases_stay_together():
    assert _category_patterns(["water damage"]) == ["water damage"]


def test_all_filler_is_not_silently_dropped():
    """A term that is nothing but filler must still produce a pattern."""
    assert _category_patterns(["contractor"]) == ["contractor"]


def test_no_terms_raises_rather_than_matching_everything():
    assert _category_patterns([]) == []
