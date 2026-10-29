"""可选的本地热键急停（pynput）。DGX 部署默认关闭。"""

from __future__ import annotations

from .config import ConfigError


def _resolve_key(keyboard, name: str):
    key = getattr(keyboard.Key, name.lower(), None)
    if key is not None:
        return key
    if len(name) == 1:
        return keyboard.KeyCode.from_char(name)
    raise ConfigError(f"无法识别的热键: {name!r}（例：f8、f9、x）")


def start_stop_hotkey(name: str | None, stop):
    """按下配置的热键即请求停止；未配置时返回 None。"""
    if not name:
        return None
    try:
        from pynput import keyboard
    except ImportError as exc:
        raise ConfigError(
            "配置了 safety.stop_hotkey，但缺少 pynput：pip install -e '.[windows]'"
        ) from exc

    target = _resolve_key(keyboard, name)

    def on_press(key):
        if key == target:
            stop.request("hotkey")
            return False
        return None

    listener = keyboard.Listener(on_press=on_press)
    listener.start()
    return listener


def stop_hotkey_listener(listener) -> None:
    if listener is not None:
        try:
            listener.stop()
        except Exception:  # noqa: BLE001
            pass
