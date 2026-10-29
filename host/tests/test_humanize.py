"""拟人参数测试：可复现、区间钳位、路径与落点。

防的故障：每次收杆间隔完全一致（像脚本）、鼠标瞬移点不中浮标、
落点永远正中导致同一种点击痕迹。
"""

from __future__ import annotations

import math
import random

from fishbot.config import HumanizeConfig
from fishbot.humanize import jitter_in_box, path, press_ms, sample_delay
from fishbot.rules import Box

CFG = HumanizeConfig()


def test_delay_in_range_and_median_ish():
    rng = random.Random(42)
    values = [sample_delay(rng, CFG) for _ in range(2000)]
    assert all(CFG.reaction_min_s <= v <= CFG.reaction_max_s for v in values)
    values.sort()
    median = values[len(values) // 2]
    assert abs(median - CFG.reaction_median_s) < 0.06


def test_delay_reproducible_with_seed():
    a = [sample_delay(random.Random(7), CFG) for _ in range(10)]
    b = [sample_delay(random.Random(7), CFG) for _ in range(10)]
    assert a == b


def test_disabled_uses_fixed_values():
    cfg = HumanizeConfig(enabled=False)
    assert sample_delay(random.Random(1), cfg) == cfg.reaction_median_s
    assert press_ms(random.Random(1), cfg) == (cfg.press_ms_min + cfg.press_ms_max) // 2


def test_press_ms_in_range():
    rng = random.Random(3)
    vals = [press_ms(rng, CFG) for _ in range(200)]
    assert all(CFG.press_ms_min <= v <= CFG.press_ms_max for v in vals)


def test_path_endpoints_and_monotonic_approach():
    rng = random.Random(11)
    pts = path(rng, (10, 10), (210, 110), CFG)
    assert (int(round(pts[0][0])), int(round(pts[0][1]))) == (10, 10)
    assert (int(round(pts[-1][0])), int(round(pts[-1][1]))) == (210, 110)
    d = [math.hypot(x - 210, y - 110) for x, y, _dt in pts]
    assert all(d[i + 1] <= d[i] + 1e-6 for i in range(len(d) - 1))


def test_path_reproducible_and_duration_scales_with_distance():
    p1 = path(random.Random(5), (0, 0), (100, 0), CFG)
    p2 = path(random.Random(5), (0, 0), (800, 0), CFG)
    assert p1 == path(random.Random(5), (0, 0), (100, 0), CFG)
    assert len(p2) > len(p1)
    assert sum(dt for *_xy, dt in p2) > sum(dt for *_xy, dt in p1)
    assert all(dt > 0 for *_xy, dt in p2)


def test_jitter_stays_inside_box_and_varies():
    rng = random.Random(19)
    box = Box(100, 100, 140, 120)
    pts = [jitter_in_box(rng, box, CFG) for _ in range(300)]
    assert all(box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1 for x, y in pts)
    assert len(set(pts)) > 5
