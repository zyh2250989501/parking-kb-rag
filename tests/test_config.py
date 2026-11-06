import os

import pytest
from pydantic import ValidationError

from parking_kb.config import load_settings, use_offline_hub


def test_settings_defaults(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    s = load_settings(env_file=None)
    assert s.deepseek_model == "deepseek-chat"
    assert s.data_dir.name == "data"


def test_settings_requires_deepseek_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        load_settings(env_file=None)


def test_offline_hub_is_the_default(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    use_offline_hub()
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_offline_hub_can_be_turned_off(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    use_offline_hub(allow_online=True)
    assert "HF_HUB_OFFLINE" not in os.environ


def test_offline_hub_keeps_explicit_setting(monkeypatch):
    """用户自己设了 HF_HUB_OFFLINE=0，就不该被默认值盖掉。"""
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    use_offline_hub()
    assert os.environ["HF_HUB_OFFLINE"] == "0"
