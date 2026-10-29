"""配置加载：三套预设都必须能直接通过校验。

防的故障：发出去的预设少字段/多字段、或改完配置 schema 没同步，用户一跑就报错。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fishbot.config import ConfigError, load_config

HERE = Path(__file__).resolve().parents[1]
PRESETS = [
    "config.dgx-windows.toml",
    "config.dgx-mac.toml",
    "config.friend-windows.toml",
]


@pytest.mark.parametrize("name", PRESETS)
def test_preset_loads_and_validates(name):
    cfg = load_config(HERE / name)
    assert cfg.bot.reel_mode in {"click", "interact_key"}
    assert len(cfg.rules.colors) == 2
    assert cfg.bot.max_runtime_min > 0


def test_dgx_presets_point_at_local_main():
    for name in ("config.dgx-windows.toml", "config.dgx-mac.toml"):
        cfg = load_config(HERE / name)
        assert cfg.capture.source.startswith("uvc:")
        assert cfg.judge.smart is not None
        assert cfg.judge.smart.model == "local-main"
        assert cfg.judge.smart.extra_body == {"reasoning_effort": "none"}


def test_friend_preset_uses_screen_capture_and_hotkey():
    cfg = load_config(HERE / "config.friend-windows.toml")
    assert cfg.capture.source == "mss:1"
    assert cfg.hid.transport == "serial:COM6"
    assert cfg.safety.stop_hotkey == "f8"
    assert cfg.judge.smart is None  # 本地模型默认关闭


def test_unknown_section_is_rejected(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("[nope]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_unknown_field_is_rejected(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("[bot]\nreel_mode = \"click\"\nnot_a_field = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_yoloe_fast_needs_prompt(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text('[judge.fast]\ntype = "yoloe"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_empty_hotkey_means_disabled(tmp_path):
    p = tmp_path / "ok.toml"
    p.write_text('[safety]\nstop_hotkey = ""\n', encoding="utf-8")
    assert load_config(p).safety.stop_hotkey is None
