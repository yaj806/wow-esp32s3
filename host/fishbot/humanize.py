"""拟人：时序与轨迹。全部随机源由调用方注入，测试可复现。"""

from __future__ import annotations

import math
import random

from .config import HumanizeConfig
from .rules import Box


def sample_delay(rng: random.Random, cfg: HumanizeConfig) -> float:
    """对数正态反应延迟，钳位到 [min, max]。"""
    if not cfg.enabled:
        return float(cfg.reaction_median_s)
    mu = math.log(max(cfg.reaction_median_s, 1e-6))
    value = rng.lognormvariate(mu, max(cfg.reaction_sigma, 1e-6))
    return float(min(cfg.reaction_max_s, max(cfg.reaction_min_s, value)))


def press_ms(rng: random.Random, cfg: HumanizeConfig) -> int:
    if not cfg.enabled:
        return int((cfg.press_ms_min + cfg.press_ms_max) // 2)
    return int(rng.randint(int(cfg.press_ms_min), int(cfg.press_ms_max)))


def sample_pause(rng: random.Random, cfg: HumanizeConfig) -> float | None:
    """按配置概率返回一次停顿秒数，不触发时返回 None。"""
    if not cfg.enabled:
        return None
    if rng.random() >= cfg.pause_prob:
        return None
    return float(rng.uniform(cfg.pause_min_s, cfg.pause_max_s))


def path(
    rng: random.Random,
    p0: tuple[float, float],
    p1: tuple[float, float],
    cfg: HumanizeConfig,
) -> list[tuple[float, float, float]]:
    """从 p0 到 p1 的路径点 (x, y, dt)，先加速后减速并带轻微弧度。"""
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return [(x0, y0, 0.0)]

    n = int(dist / max(cfg.path_step_px, 1.0)) + 1
    n = max(int(cfg.path_min_points), min(int(cfg.path_max_points), n))
    total = dist / max(cfg.path_speed_px_s, 1.0)
    total = min(cfg.path_max_s, max(cfg.path_min_s, total))
    if not cfg.enabled:
        total = dist / max(cfg.path_speed_px_s, 1.0)

    arc_px = 0.0 if not cfg.enabled else cfg.path_arc_px
    arc = arc_px * (1.0 if rng.random() < 0.5 else -1.0)
    px, py = -dy / dist, dx / dist
    dt = total / n

    pts: list[tuple[float, float, float]] = []
    for i in range(n):
        t = i / (n - 1)
        ease = t * t * (3.0 - 2.0 * t)  # smoothstep：先加速后减速
        bx, by = x0 + dx * ease, y0 + dy * ease
        offset = arc * math.sin(math.pi * ease)
        jitter_x = 0.0 if not cfg.enabled else rng.gauss(0.0, 0.4)
        jitter_y = 0.0 if not cfg.enabled else rng.gauss(0.0, 0.4)
        if i == 0:
            pts.append((x0, y0, dt))
        elif i == n - 1:
            pts.append((x1, y1, dt))
        else:
            pts.append((bx + px * offset + jitter_x, by + py * offset + jitter_y, dt))
    return pts


def jitter_in_box(rng: random.Random, box: Box, cfg: HumanizeConfig) -> tuple[int, int]:
    """落点：以框中心为均值、按框尺寸截断的正态偏移，不总是正中心。"""
    if not cfg.enabled:
        return int(round(box.cx)), int(round(box.cy))
    sigma_x = max(1.0, box.w * cfg.jitter_rel)
    sigma_y = max(1.0, box.h * cfg.jitter_rel)
    x = box.cx + rng.gauss(0.0, sigma_x)
    y = box.cy + rng.gauss(0.0, sigma_y)
    x = min(float(box.x1), max(float(box.x0), x))
    y = min(float(box.y1), max(float(box.y0), y))
    return int(round(x)), int(round(y))
