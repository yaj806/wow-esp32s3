"""热键急停测试：用假 pynput 模块验证按键匹配与停止请求。

防的故障：配置了热键却没生效（人回来按 F8 停不下来）；
没装 pynput 时静默忽略配置。
"""

from __future__ import annotations

import sys
import types

import pytest

from fishbot.bot import StopSignal
from fishbot.config import ConfigError
from fishbot.safety import start_stop_hotkey


class FakeKeyCode:
    @staticmethod
    def from_char(ch):
        return f"char:{ch}"


class FakeKey:
    f8 = "key:f8"


class FakeListener:
    def __init__(self, on_press):
        self.on_press = on_press
        self.stopped = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True


def fake_pynput(monkeypatch):
    mod = types.ModuleType("pynput")
    keyboard = types.SimpleNamespace(Key=FakeKey, KeyCode=FakeKeyCode, Listener=FakeListener)
    mod.keyboard = keyboard
    pkg = types.ModuleType("pynput.keyboard")
    pkg.Key = FakeKey
    pkg.KeyCode = FakeKeyCode
    pkg.Listener = FakeListener
    monkeypatch.setitem(sys.modules, "pynput", mod)
    monkeypatch.setitem(sys.modules, "pynput.keyboard", pkg)
    return mod


def test_disabled_returns_none():
    assert start_stop_hotkey(None, StopSignal()) is None


def test_hotkey_requests_stop(monkeypatch):
    fake_pynput(monkeypatch)
    stop = StopSignal()
    listener = start_stop_hotkey("f8", stop)
    assert listener is not None
    assert listener.on_press("key:f8") is False
    assert stop.reason == "hotkey"


def test_other_key_ignored(monkeypatch):
    fake_pynput(monkeypatch)
    stop = StopSignal()
    listener = start_stop_hotkey("f8", stop)
    assert listener.on_press("key:f9") is None
    assert stop.reason is None


def test_missing_pynput_is_config_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "pynput", None)
    with pytest.raises(ConfigError):
        start_stop_hotkey("f8", StopSignal())
