import pytest
from src.llm.router import TIER_MODELS, TOKEN_CLAMPS


def test_router_model_tiers():
    assert TIER_MODELS["conversational"].startswith("deepseek/")
    assert TIER_MODELS["fallback"].startswith("deepseek/")
    assert TIER_MODELS["vision"].startswith("deepseek/")


def test_router_token_clamps():
    assert TOKEN_CLAMPS["conversational"] <= 350
    assert TOKEN_CLAMPS["fallback"] <= 350
    assert TOKEN_CLAMPS["vision"] <= 500
