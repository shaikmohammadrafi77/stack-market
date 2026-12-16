"""Tests for project-root ``.env`` resolution and configuration precedence.

No network calls and no secrets are printed: assertions only check paths,
non-empty values and non-secret keys such as ``DATA_SOURCE``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.core.config import ENV_FILE, REPO_ROOT, Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
BACKEND_ENV = BACKEND_DIR / ".env"


def test_env_file_is_the_project_root_file() -> None:
    assert REPO_ROOT == PROJECT_ROOT
    assert ENV_FILE.is_absolute()
    assert ENV_FILE == PROJECT_ROOT / ".env"


@pytest.mark.parametrize("start_dir", [PROJECT_ROOT, BACKEND_DIR], ids=["project-root", "backend"])
def test_env_file_resolution_is_independent_of_cwd(
    monkeypatch: pytest.MonkeyPatch, start_dir: Path
) -> None:
    monkeypatch.chdir(start_dir)

    configured = Path(Settings.model_config["env_file"])

    assert configured.is_absolute()
    assert configured == ENV_FILE


@pytest.mark.parametrize("start_dir", [PROJECT_ROOT, BACKEND_DIR], ids=["project-root", "backend"])
def test_settings_load_root_env_from_any_cwd(
    monkeypatch: pytest.MonkeyPatch, start_dir: Path
) -> None:
    """The root .env is read even when the process starts in backend/."""
    if not ENV_FILE.exists():
        pytest.skip("project root .env is not present")
    expected = (dotenv_values(ENV_FILE).get("DATA_SOURCE") or "").strip().lower()
    if not expected:
        pytest.skip("project root .env has no DATA_SOURCE entry")

    monkeypatch.chdir(start_dir)
    monkeypatch.delenv("DATA_SOURCE", raising=False)

    assert Settings().data_source == expected


def test_real_environment_variable_takes_precedence_over_env_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATA_SOURCE", "yfinance")

    assert Settings().data_source == "yfinance"


def test_only_root_env_is_configured_so_backend_env_cannot_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """backend/.env (empty token) is not in the env-file chain at all."""
    configured = Path(Settings.model_config["env_file"])

    assert configured == ENV_FILE
    assert configured != BACKEND_ENV

    # If the root file carries a token, it is the one that wins: assert only
    # that it is non-empty, never compare or print the value.
    root_token = (dotenv_values(ENV_FILE).get("UPSTOX_ACCESS_TOKEN") or "").strip()
    if not root_token:
        pytest.skip("project root .env has no UPSTOX_ACCESS_TOKEN")
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)

    assert Settings().upstox_access_token


def test_blank_token_is_treated_as_unset() -> None:
    settings = Settings(UPSTOX_ACCESS_TOKEN="   ")

    assert settings.upstox_access_token is None
