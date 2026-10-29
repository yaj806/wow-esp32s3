"""规则迭代：把规则没找到、judge 找到的帧连同框存下来，供重标定。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from .config import Config
from .rules import find_bobber


def _now() -> datetime:
    return datetime.now()


def record_frame(
    dataset_dir: str | Path,
    frame: np.ndarray,
    box: Sequence[int] | None,
    source: str,
    noul_prob: float,
    meta: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> Path:
    """写 PNG + JSONL 索引；返回 PNG 路径。"""
    stamp = now or _now()
    day_dir = Path(dataset_dir) / stamp.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    name = f"{stamp.strftime('%H%M%S_%f')}_{source}.png"
    path = day_dir / name
    if not cv2.imwrite(str(path), frame):
        raise OSError(f"写帧失败: {path}")

    entry = {
        "time": stamp.isoformat(timespec="seconds"),
        "source": source,
        "box": list(box) if box is not None else None,
        "noul_prob": float(noul_prob),
        "file": name,
        "meta": meta or {},
    }
    index = day_dir / "index.jsonl"
    with index.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return path


@dataclass
class Sample:
    image: np.ndarray | None
    box: list[int] | None
    source: str
    noul_prob: float
    meta: dict[str, Any] = field(default_factory=dict)


def load_samples(dataset_dir: str | Path) -> list[Sample]:
    samples: list[Sample] = []
    for index in sorted(Path(dataset_dir).glob("*/index.jsonl")):
        for line in index.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            image = cv2.imread(str(index.parent / entry["file"]))
            samples.append(
                Sample(
                    image=image,
                    box=entry.get("box"),
                    source=entry.get("source", ""),
                    noul_prob=float(entry.get("noul_prob", 0.0)),
                    meta=entry.get("meta", {}),
                )
            )
    return samples


@dataclass
class RecalibrateResult:
    sample_count: int
    old_rate: float
    new_rate: float
    colors: list[str]
    tolerance: int

    def as_config_snippet(self) -> str:
        colors = ", ".join(f'"{c}"' for c in self.colors)
        return (
            "[rules]\n"
            f"colors = [{colors}]\n"
            f"tolerance = {self.tolerance}\n"
            f"# 命中率: 旧参数 {self.old_rate:.0%} → 新参数 {self.new_rate:.0%}"
            f"（{self.sample_count} 个样本）\n"
        )


def _bgr_to_hex(bgr: Sequence[float]) -> str:
    b, g, r = (int(round(max(0, min(255, v)))) for v in bgr)
    return f"#{r:02X}{g:02X}{b:02X}"


def _cluster_box(pixels: np.ndarray) -> tuple[list[tuple[float, float, float]], int]:
    """框内像素做 K=2 聚类；返回两个中心与建议容差。"""
    data = pixels.reshape(-1, 3).astype(np.float32)
    if len(data) > 5000:
        idx = np.linspace(0, len(data) - 1, 5000).astype(int)
        data = data[idx]
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1.0)
    _compact, labels, centers = cv2.kmeans(
        data, 2, None, criteria, 3, cv2.KMEANS_PP_CENTERS
    )
    labels = labels.reshape(-1)
    tol = 5
    for k in range(2):
        cluster = data[labels == k]
        if len(cluster) < 2:
            continue
        spread = np.abs(cluster - centers[k]).max(axis=1)
        tol = max(tol, int(np.ceil(np.percentile(spread, 95))))
    return [tuple(float(v) for v in c) for c in centers], min(60, tol)


def suggest_colors(image: np.ndarray, box: Sequence[int]) -> tuple[list[str], int]:
    """给定框，输出框内两种主色与建议容差（calibrate-colors 用）。"""
    x0, y0, x1, y1 = (int(v) for v in box)
    x0, y0 = max(0, x0), max(0, y0)
    x1 = min(image.shape[1], x1)
    y1 = min(image.shape[0], y1)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        raise ValueError("标定框为空")
    centers, tol = _cluster_box(crop)
    centers.sort(key=lambda c: -(c[0] + c[1] + c[2]))
    return [_bgr_to_hex(c) for c in centers], tol


def _hit(image: np.ndarray, box: Sequence[int] | None, cfg: Config, colors, tol) -> bool:
    found = find_bobber(
        image,
        cfg.rules.roi,
        colors,
        tol,
        cfg.rules.search_radius,
        cfg.rules.min_area,
        cfg.rules.max_area,
    )
    if found is None:
        return False
    if box is None:
        return True
    x0, y0, x1, y1 = box
    inside = x0 <= found.cx <= x1 and y0 <= found.cy <= y1
    inter_x0, inter_y0 = max(x0, found.x0), max(y0, found.y0)
    inter_x1, inter_y1 = min(x1, found.x1), min(y1, found.y1)
    inter = max(0, inter_x1 - inter_x0) * max(0, inter_y1 - inter_y0)
    union = (x1 - x0) * (y1 - y0) + found.w * found.h - inter
    iou = inter / union if union > 0 else 0.0
    return inside or iou >= 0.3


def recalibrate(dataset_dir: str | Path, cfg: Config) -> RecalibrateResult:
    """对已收集样本做颜色聚类，报告旧/新参数的命中率；不自动改配置。"""
    samples = [s for s in load_samples(dataset_dir) if s.image is not None and s.box]
    if not samples:
        return RecalibrateResult(0, 0.0, 0.0, list(cfg.rules.colors), cfg.rules.tolerance)

    all_pixels = []
    for s in samples:
        x0, y0, x1, y1 = s.box
        crop = s.image[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if crop.size:
            all_pixels.append(crop.reshape(-1, 3))
    if not all_pixels:
        return RecalibrateResult(0, 0.0, 0.0, list(cfg.rules.colors), cfg.rules.tolerance)

    centers, tol = _cluster_box(np.concatenate(all_pixels))
    centers.sort(key=lambda c: -(c[0] + c[1] + c[2]))
    colors = [_bgr_to_hex(c) for c in centers]

    old_colors = list(cfg.rules.colors)
    old_tol = cfg.rules.tolerance
    old_hits = sum(_hit(s.image, s.box, cfg, old_colors, old_tol) for s in samples)
    new_hits = sum(_hit(s.image, s.box, cfg, colors, tol) for s in samples)
    n = len(samples)
    return RecalibrateResult(n, old_hits / n, new_hits / n, colors, tol)
