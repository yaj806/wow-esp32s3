"""规则层：永远可用的兜底判定。

所有阈值由调用方传入（来自配置），函数内不写死。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np


@dataclass(frozen=True)
class Box:
    """整帧坐标系下的矩形框。"""

    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    def as_list(self) -> list[int]:
        return [self.x0, self.y0, self.x1, self.y1]


def hex_to_bgr(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return np.array([b, g, r], dtype=np.int16)


def color_mask(image: np.ndarray, hex_color: str, tolerance: int) -> np.ndarray:
    color = hex_to_bgr(hex_color)
    lower = np.clip(color - tolerance, 0, 255).astype(np.uint8)
    upper = np.clip(color + tolerance, 0, 255).astype(np.uint8)
    return cv2.inRange(image, lower, upper)


def find_bobber(
    frame: np.ndarray,
    roi: Sequence[int] | None,
    colors: Sequence[str],
    tol: int,
    radius: int,
    min_area: int,
    max_area: int,
) -> Box | None:
    """双色浮标：颜色 1 与膨胀后的颜色 2 求交，取面积最大连通域的外接框与质心。

    质心用连通域真实质心，而不是原版第一个像素（fish.py:203），
    否则鼠标总是点到浮标的左上角。
    """
    if len(colors) < 2:
        raise ValueError("find_bobber 需要两种颜色")
    ox, oy = 0, 0
    view = frame
    if roi is not None:
        x0, y0, x1, y1 = (int(v) for v in roi)
        x0, y0 = max(0, x0), max(0, y0)
        x1 = min(frame.shape[1], x1)
        y1 = min(frame.shape[0], y1)
        if x1 <= x0 or y1 <= y0:
            return None
        view = frame[y0:y1, x0:x1]
        ox, oy = x0, y0

    mask1 = color_mask(view, colors[0], tol)
    mask2 = color_mask(view, colors[1], tol)
    if not mask1.any() or not mask2.any():
        return None

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1))
    matches = cv2.bitwise_and(mask1, cv2.dilate(mask2, kernel))
    if not matches.any():
        return None

    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(matches, connectivity=8)
    best = None
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if min_area <= area <= max_area:
            if best is None or area > best[0]:
                best = (area, i)
    if best is None:
        return None

    # 交点只覆盖颜色 1；向外扩到同一浮标的两种颜色，框住整个浮标再取质心。
    _area, idx = best
    union = cv2.bitwise_or(mask1, mask2)
    count_u, labels_u, stats_u, cents_u = cv2.connectedComponentsWithStats(union, connectivity=8)
    overlap = np.bincount(labels_u[labels == idx].ravel(), minlength=count_u)
    overlap[0] = 0
    uid = int(np.argmax(overlap))
    if uid == 0:
        uid = idx

    x = int(stats_u[uid, cv2.CC_STAT_LEFT]) + ox
    y = int(stats_u[uid, cv2.CC_STAT_TOP]) + oy
    w = int(stats_u[uid, cv2.CC_STAT_WIDTH])
    h = int(stats_u[uid, cv2.CC_STAT_HEIGHT])
    return Box(x, y, x + w, y + h)


def _gray_blur(frame: np.ndarray) -> np.ndarray:
    gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.GaussianBlur(gray, (5, 5), 0)


def bite_changed(
    baseline: np.ndarray,
    curr: np.ndarray,
    pixel_thr: int,
    ratio_thr: float,
    p90_thr: float,
) -> bool:
    """沿用原版差分逻辑：变化像素比例与 P90 同时超阈值。"""
    diff = cv2.absdiff(_gray_blur(baseline), _gray_blur(curr))
    ratio = float(np.mean(diff > pixel_thr))
    local = float(np.percentile(diff, 90))
    return ratio > ratio_thr and local > p90_thr


class BiteMonitor:
    """连续 N 帧满足差分条件才算咬钩，滤掉单帧压缩噪声。"""

    def __init__(
        self,
        baseline: np.ndarray,
        pixel_thr: int,
        ratio_thr: float,
        p90_thr: float,
        consecutive: int = 2,
    ) -> None:
        self.baseline = baseline
        self.pixel_thr = int(pixel_thr)
        self.ratio_thr = float(ratio_thr)
        self.p90_thr = float(p90_thr)
        self.consecutive = max(1, int(consecutive))
        self.streak = 0

    def update(self, curr: np.ndarray) -> bool:
        if bite_changed(self.baseline, curr, self.pixel_thr, self.ratio_thr, self.p90_thr):
            self.streak += 1
        else:
            self.streak = 0
        return self.streak >= self.consecutive


def whisper_color_present(
    frame: np.ndarray,
    chat_roi: Sequence[int] | None,
    color: str,
    tol: int,
    min_pixels: int,
) -> bool:
    """聊天框区域出现足够多的密语颜色像素。"""
    view = frame
    if chat_roi is not None:
        x0, y0, x1, y1 = (int(v) for v in chat_roi)
        x0, y0 = max(0, x0), max(0, y0)
        x1 = min(frame.shape[1], x1)
        y1 = min(frame.shape[0], y1)
        if x1 <= x0 or y1 <= y0:
            return False
        view = frame[y0:y1, x0:x1]
    mask = color_mask(view, color, tol)
    return int(cv2.countNonZero(mask)) >= min_pixels


def frame_frozen(prev: np.ndarray, curr: np.ndarray, thr: float) -> bool:
    """画面几乎不变（掉线/卡死的规则信号），持续性由调用方计时。"""
    p = prev if prev.ndim == 2 else cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY)
    c = curr if curr.ndim == 2 else cv2.cvtColor(curr, cv2.COLOR_BGR2GRAY)
    if p.shape != c.shape:
        return False
    return float(np.mean(cv2.absdiff(p, c))) <= float(thr)
