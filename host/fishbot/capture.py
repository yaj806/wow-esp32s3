"""采集：UVC 采集卡（后台线程取最新帧）与文件源（离线开发/测试）。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from .config import ConfigError

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
VIDEO_EXTS = {".mp4", ".avi", ".mkv", ".mov", ".m4v"}


class FrameSource(Protocol):
    def read(self) -> np.ndarray: ...
    def latest(self) -> np.ndarray: ...
    @property
    def size(self) -> tuple[int, int]: ...
    def close(self) -> None: ...


class FileSource:
    """视频文件或图片目录（按文件名排序），离线开发与冒烟测试用。"""

    def __init__(self, path: str | Path, loop: bool = True) -> None:
        self.path = Path(path)
        self.loop = bool(loop)
        self._cap = None
        self._images: list[Path] = []
        self._idx = 0
        self._last: np.ndarray | None = None
        self._lock = threading.Lock()

        if self.path.is_dir():
            self._images = sorted(
                p for p in self.path.iterdir() if p.suffix.lower() in IMAGE_EXTS
            )
            if not self._images:
                raise FileNotFoundError(f"{self.path} 下没有图片")
            first = cv2.imread(str(self._images[0]))
            if first is None:
                raise OSError(f"无法读取 {self._images[0]}")
            self._size = (first.shape[1], first.shape[0])
        elif self.path.is_file() and self.path.suffix.lower() in VIDEO_EXTS:
            self._cap = cv2.VideoCapture(str(self.path))
            if not self._cap.isOpened():
                raise OSError(f"无法打开视频 {self.path}")
            w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self._size = (w, h)
        else:
            raise FileNotFoundError(f"找不到可用的视频/图片目录: {self.path}")

    @property
    def size(self) -> tuple[int, int]:
        return self._size

    def read(self) -> np.ndarray:
        with self._lock:
            return self._read_locked()

    def _read_locked(self) -> np.ndarray:
        if self._cap is not None:
            ok, frame = self._cap.read()
            if not ok:
                if self.loop:
                    self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = self._cap.read()
                if not ok:
                    if self._last is None:
                        raise OSError("视频读帧失败")
                    return self._last
            self._last = frame
            return frame

        frame = cv2.imread(str(self._images[self._idx]))
        if frame is None:
            frame = self._last
            if frame is None:
                raise OSError(f"无法读取 {self._images[self._idx]}")
        self._last = frame
        self._idx += 1
        if self._idx >= len(self._images):
            self._idx = 0 if self.loop else len(self._images) - 1
        return frame

    def latest(self) -> np.ndarray:
        with self._lock:
            if self._last is None:
                return self._read_locked()
            return self._last

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


class UvcSource:
    """采集卡：后台线程持续读帧，latest() 永远给最新一帧，避免积压延迟。"""

    def __init__(
        self,
        device: str | int,
        width: int,
        height: int,
        fps: int,
        capture_factory=None,
    ) -> None:
        factory = capture_factory or (lambda d: cv2.VideoCapture(d, cv2.CAP_V4L2))
        dev: str | int = int(device) if isinstance(device, str) and device.isdigit() else device
        self._cap = factory(dev)
        if not self._cap.isOpened():
            raise OSError(f"无法打开采集设备 {device}")
        # 优先 MJPG：很多采集卡在 YUYV 下跑不到高帧率。
        self._cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(width))
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(height))
        self._cap.set(cv2.CAP_PROP_FPS, int(fps))
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._size = (
            int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or int(width),
            int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or int(height),
        )
        self._lock = threading.Lock()
        self._latest: np.ndarray | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="uvc-reader", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            ok, frame = self._cap.read()
            if not ok:
                time.sleep(0.005)
                continue
            with self._lock:
                self._latest = frame

    @property
    def size(self) -> tuple[int, int]:
        return self._size

    def latest(self) -> np.ndarray:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with self._lock:
                if self._latest is not None:
                    return self._latest
            time.sleep(0.005)
        raise OSError("5 秒内没有从采集卡读到画面")

    def read(self) -> np.ndarray:
        return self.latest()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._cap.release()


class MssSource:
    """本机截屏（可选依赖 mss）：游戏机与程序在同一台电脑时使用。"""

    def __init__(self, monitor: int = 1) -> None:
        try:
            import mss
        except ImportError as exc:
            raise ConfigError("需要 mss：pip install -e '.[windows]'") from exc
        self._mss = mss.mss()
        self._monitor = self._mss.monitors[int(monitor)]
        self._size = (int(self._monitor["width"]), int(self._monitor["height"]))
        self._lock = threading.Lock()
        self._last: np.ndarray | None = None

    @property
    def size(self) -> tuple[int, int]:
        return self._size

    def read(self) -> np.ndarray:
        with self._lock:
            shot = np.asarray(self._mss.grab(self._monitor))
            frame = cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
            self._last = frame
            return frame

    def latest(self) -> np.ndarray:
        with self._lock:
            if self._last is None:
                shot = np.asarray(self._mss.grab(self._monitor))
                self._last = cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
            return self._last

    def close(self) -> None:
        try:
            self._mss.close()
        except Exception:  # noqa: BLE001
            pass


def open_source(spec: str) -> FrameSource:
    """`file:<path>` / `uvc:<dev>` 或纯路径。"""
    if spec.startswith("uvc:"):
        raise ValueError("open_source 需要分辨率参数，请用 make_source")
    if spec.startswith("file:"):
        return FileSource(spec[len("file:"):])
    return FileSource(spec)


def make_source(spec: str, width: int, height: int, fps: int) -> FrameSource:
    if spec.startswith("uvc:"):
        return UvcSource(spec[len("uvc:"):], width, height, fps)
    if spec.startswith("mss:"):
        return MssSource(int(spec[len("mss:"):] or 1))
    if spec == "mss":
        return MssSource(1)
    if spec.startswith("file:"):
        return FileSource(spec[len("file:"):])
    return FileSource(spec)
