"""测试用合成画面工具：不依赖采集卡与摄像头。"""

from __future__ import annotations

import cv2
import numpy as np

COLOR_1 = "#2A130F"
COLOR_2 = "#14172A"


def hex_to_bgr(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return np.array([b, g, r], dtype=np.int16)


def water(width: int = 320, height: int = 240, seed: int = 0, level: int = 120) -> np.ndarray:
    """有噪声的水面，模拟压缩噪声与波纹，防止规则把噪声当成浮标。"""
    rng = np.random.default_rng(seed)
    base = np.full((height, width, 3), level, dtype=np.int16)
    noise = rng.integers(-6, 7, (height, width, 3), dtype=np.int16)
    return np.clip(base + noise, 0, 255).astype(np.uint8)


def draw_bobber(
    frame: np.ndarray,
    cx: int,
    cy: int,
    size: int = 6,
    color1: str = COLOR_1,
    color2: str = COLOR_2,
) -> tuple[int, int, int, int]:
    """画双色浮标块，返回 (x0, y0, x1, y1)。"""
    c1 = hex_to_bgr(color1)
    c2 = hex_to_bgr(color2)
    x0, y0 = cx - size, cy - size
    x1, y1 = cx + size, cy + size
    frame[y0:y1 + 1, x0:x0 + size + 1] = c1.astype(np.uint8)
    frame[y0:y1 + 1, x0 + size + 1:x1 + 1] = c2.astype(np.uint8)
    return x0, y0, x1, y1


def draw_splash(frame: np.ndarray, cx: int, cy: int, radius: int = 40) -> None:
    cv2.circle(frame, (cx, cy), radius, (250, 250, 250), -1)


def write_frame_dir(path, frames, prefix: str = "f") -> None:
    path.mkdir(parents=True, exist_ok=True)
    for i, frame in enumerate(frames):
        cv2.imwrite(str(path / f"{prefix}{i:04d}.png"), frame)
