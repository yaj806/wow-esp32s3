"""音频水花检测（可选）。

导入本模块永不依赖 sounddevice；只有真正创建 MicSource 时才需要它。
"""

from __future__ import annotations

import math
import time
from typing import Callable

import numpy as np

try:  # pragma: no cover - 取决于机器是否装了音频库
    import sounddevice as _sd
except Exception:  # noqa: BLE001 - 缺 PortAudio 也是 Exception 的一种
    _sd = None


def available() -> bool:
    """本机是否具备采集音频的能力。"""
    return _sd is not None


def rms_db(block: np.ndarray) -> float:
    """float32 单声道块的 RMS 分贝（满量程 1.0 = 0 dB）。"""
    data = np.asarray(block, dtype=np.float32).reshape(-1)
    if data.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(np.square(data))))
    return 20.0 * math.log10(max(rms, 1e-6))


class SplashDetector:
    """过阈值触发，冷却期内不重复。纯逻辑，可在没有声卡时单测。"""

    def __init__(
        self,
        threshold_db: float,
        cooldown_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold_db = float(threshold_db)
        self.cooldown_s = float(cooldown_s)
        self._clock = clock
        self._last_trigger: float | None = None
        self.last_db = -120.0

    def update(self, block: np.ndarray) -> bool:
        level = rms_db(block)
        self.last_db = level
        if level < self.threshold_db:
            return False
        now = self._clock()
        if self._last_trigger is not None and now - self._last_trigger < self.cooldown_s:
            return False
        self._last_trigger = now
        return True


class MicSource:
    """sounddevice 输入流 → SplashDetector；poll() 取最近一次触发。"""

    def __init__(
        self,
        device: str | int | None,
        samplerate: int,
        detector: SplashDetector,
        blocksize: int = 1024,
    ) -> None:
        if _sd is None:
            raise RuntimeError("缺少 sounddevice / PortAudio，无法采集音频")
        self.detector = detector
        self._triggered = False
        self._stream = _sd.InputStream(
            device=device,
            channels=1,
            samplerate=samplerate,
            blocksize=blocksize,
            dtype="float32",
            callback=self._callback,
        )

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if self.detector.update(np.asarray(indata, dtype=np.float32).reshape(-1)):
            self._triggered = True

    def start(self) -> None:
        self._stream.start()

    def poll(self) -> bool:
        hit = self._triggered
        self._triggered = False
        return hit

    def close(self) -> None:
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:  # noqa: BLE001
            pass
