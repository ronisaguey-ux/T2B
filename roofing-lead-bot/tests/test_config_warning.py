import os
import logging
import pytest
from unittest.mock import patch


def test_config_no_warning_when_single_env(caplog):
    """When only the canonical parent .env exists, no precedence warning should be logged."""
    from config import Settings
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_env = os.path.join(base_dir, ".env")
    assert not os.path.exists(local_env), "Precondition: roofing-lead-bot/.env must not exist"

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="config"):
        _ = Settings(ENVIRONMENT="development")
    warning_messages = [
        r.message for r in caplog.records
        if "won" in r.message.lower() or "precedence" in r.message.lower()
    ]
    assert len(warning_messages) == 0, f"Unexpected precedence warning: {warning_messages}"


def test_config_warns_on_nested_env_mocked(caplog):
    """When both roofing-lead-bot/.env and ../.env exist, Settings must log a prominent warning naming which one won."""
    from config import Settings
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_env = os.path.join(base_dir, ".env")
    parent_env = os.path.join(os.path.dirname(base_dir), ".env")

    real_exists = os.path.exists

    def mock_exists(path):
        if path in (local_env, parent_env, ".env", "../.env"):
            return True
        return real_exists(path)

    caplog.clear()
    with patch("os.path.exists", side_effect=mock_exists):
        with caplog.at_level(logging.WARNING, logger="config"):
            _ = Settings(ENVIRONMENT="development")

    warning_records = [
        r for r in caplog.records
        if r.levelno >= logging.WARNING and ("won" in r.message.lower() or "precedence" in r.message.lower())
    ]
    assert len(warning_records) > 0, "Settings must log a warning when both local .env and parent .env exist"
    assert any(".env" in r.message and "won" in r.message.lower() for r in warning_records), (
        "Warning must name which .env won"
    )


def test_config_warns_on_nested_env_real_file(caplog):
    """End-to-end check with a temporary physical file in roofing-lead-bot/."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_env = os.path.join(base_dir, ".env")
    assert not os.path.exists(local_env), "Precondition: roofing-lead-bot/.env must not exist"

    from config import Settings
    try:
        with open(local_env, "w") as f:
            f.write("# temporary test env\n")
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="config"):
            _ = Settings(ENVIRONMENT="development")

        warning_records = [
            r for r in caplog.records
            if r.levelno >= logging.WARNING and "won" in r.message.lower()
        ]
        assert len(warning_records) > 0, "Settings must log a warning when both local and parent .env exist"
        assert any("roofing-lead-bot/.env won" in r.message for r in warning_records), (
            "Warning must state that roofing-lead-bot/.env won"
        )
    finally:
        if os.path.exists(local_env):
            os.remove(local_env)
