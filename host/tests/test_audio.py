"""音频水花检测：没有 sounddevice 也必须能导入和单测（DGX 上声卡是可选的）。

防的故障：底噪把收杆变成连点、冷却失效导致一次水花多次收杆。
"""

from __future__ import annotations

import numpy as np

from fishbot.audio import SplashDetector, available, rms_db


def _burst(amplitude: float, n: int = 1024) -> np.ndarray:
    rng = np.random.default_rng(1)
    return (rng.standard_normal(n) * amplitude).astype(np.float32)


def test_module_imports_without_sounddevice():
    assert isinstance(available(), bool)


def test_rms_db_of_silence_is_very_low():
    assert rms_db(np.zeros(512, dtype=np.float32)) < -80


def test_noise_floor_does_not_trigger():
    det = SplashDetector(threshold_db=-20.0, cooldown_s=1.0)
    for _ in range(20):
        assert det.update(_burst(0.005)) is False


def test_loud_splash_triggers_once():
    det = SplashDetector(threshold_db=-20.0, cooldown_s=1.0)
    assert det.update(_burst(0.5)) is True


def test_cooldown_suppresses_repeat():
    clock = [100.0]
    det = SplashDetector(threshold_db=-20.0, cooldown_s=1.0, clock=lambda: clock[0])
    assert det.update(_burst(0.5)) is True
    clock[0] += 0.5
    assert det.update(_burst(0.5)) is False
    clock[0] += 0.6
    assert det.update(_burst(0.5)) is True


def test_quiet_block_resets_nothing_but_never_triggers():
    det = SplashDetector(threshold_db=-20.0, cooldown_s=1.0)
    assert det.update(np.zeros(256, dtype=np.float32)) is False
