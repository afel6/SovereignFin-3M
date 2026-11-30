"""The project Streamlit config binds to localhost, runs headless and sends no usage stats."""

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_streamlit_config_binds_locally_headless_without_usage_stats() -> None:
    """Catches a missing or wrong .streamlit/config.toml at the repository root."""
    path = REPO_ROOT / ".streamlit" / "config.toml"
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    assert config["server"]["address"] == "127.0.0.1"
    assert config["server"]["headless"] is True
    assert config["browser"]["gatherUsageStats"] is False


def test_streamlit_config_hides_developer_toolbar_options() -> None:
    """Catches a missing [client] toolbarMode, which leaves the Deploy button visible."""
    path = REPO_ROOT / ".streamlit" / "config.toml"
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    assert config["client"]["toolbarMode"] == "viewer"
