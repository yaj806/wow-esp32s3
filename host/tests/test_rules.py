"""规则层测试：浮标定位、咬钩差分、密语颜色、冻结画面。

这些防的是真实故障：质心取错导致鼠标点到浮标边缘、把噪声当浮标、
把浮标轻微起伏当咬钩、掉线后空转。
"""

from __future__ import annotations

import numpy as np
import pytest

from _frames import COLOR_1, COLOR_2, draw_bobber, water
from fishbot.rules import (
    BiteMonitor,
    find_bobber,
    frame_frozen,
    whisper_color_present,
)


def test_find_bobber_centroid_is_true_centroid():
    frame = water()
    draw_bobber(frame, 160, 120, size=7)
    box = find_bobber(frame, None, [COLOR_1, COLOR_2], 10, 20, 20, 2000)
    assert box is not None
    assert abs(box.cx - 160) <= 5, f"质心偏了：{box.cx}"
    assert abs(box.cy - 120) <= 5, f"质心偏了：{box.cy}"
    assert box.w > 0 and box.h > 0


def test_find_bobber_roi_offsets_to_full_frame():
    frame = water(width=400, height=300)
    draw_bobber(frame, 300, 200, size=6)
    box = find_bobber(frame, (200, 100, 400, 300), [COLOR_1, COLOR_2], 10, 20, 20, 2000)
    assert box is not None
    assert abs(box.cx - 300) <= 5 and abs(box.cy - 200) <= 5


def test_find_bobber_ignores_scattered_dots():
    frame = water(seed=3)
    c1 = np.array([15, 19, 42], dtype=np.uint8)
    c2 = np.array([42, 23, 20], dtype=np.uint8)
    for x, y in [(40, 40), (200, 50), (120, 180), (260, 200)]:
        frame[y:y + 2, x:x + 2] = c1
        frame[y:y + 2, x + 3:x + 5] = c2
    assert find_bobber(frame, None, [COLOR_1, COLOR_2], 10, 20, 60, 2000) is None


def test_find_bobber_returns_none_without_bobber():
    assert find_bobber(water(), None, [COLOR_1, COLOR_2], 10, 20, 20, 2000) is None


def test_bite_changed_static_noise_does_not_trigger():
    a = water(seed=1)
    b = water(seed=2)
    monitor = BiteMonitor(a, pixel_thr=20, ratio_thr=0.08, p90_thr=40, consecutive=2)
    assert monitor.update(b) is False


def test_bite_changed_small_bob_does_not_trigger():
    a = water(seed=1)
    b = a.copy()
    draw_bobber(b, 160, 123, size=7)  # 浮标只上下动 3px
    monitor = BiteMonitor(a, pixel_thr=20, ratio_thr=0.08, p90_thr=40, consecutive=2)
    assert monitor.update(b) is False


def test_bite_changed_splash_triggers_within_two_frames():
    from _frames import draw_splash

    a = water(seed=1)
    b = a.copy()
    draw_splash(b, 160, 120, radius=60)
    monitor = BiteMonitor(a, pixel_thr=20, ratio_thr=0.08, p90_thr=40, consecutive=2)
    assert monitor.update(b) is False
    assert monitor.update(b) is True


def test_whisper_color_present_in_chat_roi():
    frame = water()
    frame[10:30, 260:300] = (255, 0, 255)
    assert whisper_color_present(frame, (250, 0, 320, 60), "#FF00FF", 20, 40) is True
    assert whisper_color_present(frame, (0, 0, 100, 100), "#FF00FF", 20, 40) is False


def test_frame_frozen_after_idle_frames():
    a = water(seed=1)
    # 掉线时采集卡重复输出同一帧，最多带 ±1 压缩噪声。
    rng = np.random.default_rng(9)
    b = np.clip(a.astype(np.int16) + rng.integers(-1, 2, a.shape, dtype=np.int16), 0, 255).astype(np.uint8)
    assert frame_frozen(a, b, 2.0) is True
    c = a.copy()
    c[100:140, 100:140] = 250
    assert frame_frozen(a, c, 2.0) is False
