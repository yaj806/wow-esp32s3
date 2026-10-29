"""监督线程：独立于主循环，按间隔看最新帧，判定是否该停手。

judge 调用慢也不会卡住钓鱼主循环；规则层永远参与，模型只是额外的层。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from . import dataset as dataset_mod
from .config import Config
from .decide import supervise
from .questions import SCREEN_STATE, WHISPER_VISIBLE
from .rules import frame_frozen, whisper_color_present

log = logging.getLogger(__name__)


class Supervisor(threading.Thread):
    def __init__(
        self,
        source,
        config: Config,
        chain=None,
        stop=None,
        logger=None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(name="fishbot-supervisor", daemon=True)
        if stop is None:
            from .bot import StopSignal

            stop = StopSignal()
        self.source = source
        self.cfg = config
        self.chain = chain
        self.stop = stop
        self.logger = logger
        self._clock = clock
        self._sleep = sleep
        self._prev: Any = None
        self._frozen_since: float | None = None
        self._halt = threading.Event()

    def halt(self) -> None:
        self._halt.set()

    def _event(self, kind: str, **fields: Any) -> None:
        if self.logger is not None:
            self.logger.event(kind, **fields)

    def _rule_signals(self, frame) -> dict[str, bool]:
        r = self.cfg.rules
        whisper = whisper_color_present(
            frame, r.chat_roi, r.whisper_color, r.whisper_tolerance, r.whisper_min_pixels
        )
        frozen = False
        if self._prev is not None and frame_frozen(self._prev, frame, r.frozen_thr):
            if self._frozen_since is None:
                self._frozen_since = self._clock()
            frozen = (self._clock() - self._frozen_since) >= r.frozen_s
        else:
            self._frozen_since = None
        self._prev = frame
        return {"whisper": whisper, "frozen": frozen}

    def step(self) -> str | None:
        """跑一轮监督；返回停止原因（或 None）。"""
        frame = self.source.latest()
        signals = self._rule_signals(frame)
        answers = None
        if self.chain is not None:
            t0 = self._clock()
            try:
                answers = self.chain.ask(
                    frame,
                    {"task": "supervise"},
                    [SCREEN_STATE, WHISPER_VISIBLE],
                    tier="smart",
                )
            except Exception as exc:  # noqa: BLE001 - 监督线程不能死
                log.warning("监督 judge 异常: %s", exc)
                answers = None
            self._event(
                "judge",
                stage="supervise",
                latency_ms=round((self._clock() - t0) * 1000.0, 1),
                answers=answers,
                failed=answers is None,
            )
            self._maybe_record_disagreement(frame, signals, answers)

        action = supervise(signals, answers)
        self._event("supervise", signals=signals, action=action.reason, answers=bool(answers))
        if action.stop and action.reason:
            self.stop.request(action.reason)
            return action.reason
        return None

    def _maybe_record_disagreement(self, frame, signals: dict[str, bool], answers) -> None:
        if not answers or not self.cfg.dataset.enabled:
            return
        prob = answers.get(WHISPER_VISIBLE.id)
        if prob is None:
            return
        judge_says = prob >= 0.7
        if judge_says == signals["whisper"]:
            return
        try:
            path = dataset_mod.record_frame(
                self.cfg.dataset.dir,
                frame,
                box=None,
                source="disagree",
                noul_prob=float(prob),
                meta={"rule_whisper": signals["whisper"], "judge_whisper": judge_says},
            )
            self._event("dataset", path=str(path), reason="supervise_disagreement")
        except OSError as exc:
            self._event("dataset_error", error=str(exc))

    def run(self) -> None:
        self._event("supervisor_start", interval_s=self.cfg.supervisor.interval_s)
        while not self._halt.is_set() and not self.stop.is_set():
            try:
                reason = self.step()
            except Exception as exc:  # noqa: BLE001
                log.warning("监督循环异常: %s", exc)
                reason = None
            if reason:
                break
            self._sleep(self.cfg.supervisor.interval_s)
        self._event("supervisor_stop")
