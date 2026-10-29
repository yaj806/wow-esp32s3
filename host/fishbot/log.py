"""运行日志：runs/<时间戳>.jsonl，不存图片除非显式开启。"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np


class JsonlLogger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8")
        self._lock = threading.Lock()

    def event(self, kind: str, **fields: Any) -> None:
        record = {
            "time": datetime.now().isoformat(timespec="milliseconds"),
            "kind": kind,
            **fields,
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.close()


def open_run_log(directory: str | Path) -> JsonlLogger:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    path = Path(directory) / f"{stamp}.jsonl"
    n = 1
    while path.exists():
        path = Path(directory) / f"{stamp}_{n}.jsonl"
        n += 1
    return JsonlLogger(path)


class FrameSaver:
    """save_frames=true 时才存，且不超过 max_frames 张。"""

    def __init__(self, directory: str | Path, enabled: bool, max_frames: int) -> None:
        self.directory = Path(directory)
        self.enabled = bool(enabled)
        self.max_frames = max(0, int(max_frames))
        self.saved = 0
        self._lock = threading.Lock()

    def save(self, frame: np.ndarray, tag: str) -> str | None:
        if not self.enabled:
            return None
        with self._lock:
            if self.saved >= self.max_frames:
                return None
            self.saved += 1
            seq = self.saved
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{datetime.now().strftime('%H%M%S_%f')}_{seq:03d}_{tag}.png"
        if not cv2.imwrite(str(path), frame):
            return None
        return str(path)
