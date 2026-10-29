"""主流程状态机。

CAST → SETTLE → LOCATE → AIM → BASELINE → MONITOR → REEL → LOOT_WAIT → CAST

关键安全点：任何退出路径先 release_all()；每个状态切换点检查停止标志；
AIM 等到 ESP32 的 ok 回复后才允许拍基准帧。
"""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Callable, Sequence

import numpy as np

from . import audio as audio_mod
from . import dataset as dataset_mod
from . import humanize
from .config import Config, ConfigError
from .decide import locate_choice
from .hid import HidHalted, frame_to_abs
from .questions import BOBBER_BOX, BOBBER_PRESENT
from .rules import BiteMonitor, Box, find_bobber

log = logging.getLogger(__name__)

STOP_MESSAGES = {
    "whisper": "有人私聊你，已停手",
    "frozen": "画面冻结或掉线，已停手",
    "in_combat": "进入战斗，已停手",
    "bags_full": "背包已满，已停手",
    "dialog": "有对话框/弹窗，已停手",
    "disconnected": "掉线或回到登录界面，已停手",
    "locate_failed": "连续找不到浮标，已停手",
    "max_runtime": "达到最长运行时间，已停手",
    "halted": "ESP32 物理急停或串口异常，已停手",
    "interrupt": "用户中断，已停手",
    "error": "发生异常，已停手",
    "max_cycles": "达到循环上限，正常结束",
}


class StopSignal:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason: str | None = None
        self._lock = threading.Lock()

    def request(self, reason: str) -> None:
        with self._lock:
            if not self._event.is_set():
                self._reason = reason
                self._event.set()

    @property
    def reason(self) -> str | None:
        return self._reason

    def is_set(self) -> bool:
        return self._event.is_set()

    def check(self) -> str | None:
        return self._reason if self._event.is_set() else None


class Bot:
    def __init__(
        self,
        config: Config,
        source,
        hid,
        chain=None,
        stop: StopSignal | None = None,
        logger=None,
        frame_saver=None,
        splash=None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        out: Callable[[str], None] = print,
    ) -> None:
        self.cfg = config
        self.source = source
        self.hid = hid
        self.chain = chain
        self.stop = stop or StopSignal()
        self.logger = logger
        self.frame_saver = frame_saver
        self.splash = splash
        self.rng = rng or random.Random()
        self._clock = clock
        self._sleep = sleep
        self._out = out
        self._started: float | None = None
        self._locate_failures = 0
        self._cycles = 0
        self._validate()

    # ---- 配置与工具 ----
    def _validate(self) -> None:
        cfg = self.cfg
        if cfg.bot.reel_mode == "click" and cfg.bot.bite_source == "audio":
            raise ConfigError(
                "reel_mode=click 需要定位浮标，bite_source 不能是 audio（用 diff 或 either）"
            )
        if cfg.bot.bite_source in {"audio", "either"}:
            audio_ok = self.splash is not None or (cfg.audio.enabled and audio_mod.available())
            if not audio_ok:
                raise ConfigError(
                    f"bite_source={cfg.bot.bite_source} 需要音频，但音频不可用"
                )

    def _event(self, kind: str, **fields: Any) -> None:
        if self.logger is not None:
            self.logger.event(kind, **fields)

    def _state(self, name: str, **fields: Any) -> None:
        self._event("state", name=name, cycle=self._cycles, **fields)

    def _hid_call(self, fn, *args):
        reply = fn(*args)
        cmds = getattr(self.hid, "commands", None)
        if cmds:
            self._event("hid", command=cmds[-1], reply=reply)
        return reply

    def _guard(self) -> str | None:
        reason = self.stop.check()
        if reason:
            return reason
        if self._started is not None and self._clock() - self._started >= self.cfg.bot.max_runtime_min * 60.0:
            return "max_runtime"
        return None

    def _nap(self, seconds: float) -> None:
        if seconds <= 0:
            return
        deadline = self._clock() + seconds
        while True:
            if self._guard():
                return
            remaining = deadline - self._clock()
            if remaining <= 0:
                return
            self._sleep(min(remaining, 0.25))

    def _monitor_roi(self, box: Box, shape: Sequence[int]) -> tuple[int, int, int, int]:
        h, w = int(shape[0]), int(shape[1])
        pad = max(int(self.cfg.bot.monitor_pad), min(box.w, box.h) // 2)
        return (
            max(0, int(box.x0) - pad),
            max(0, int(box.y0) - pad),
            min(w, int(box.x1) + pad),
            min(h, int(box.y1) + pad),
        )

    # ---- 各状态 ----
    def _cast(self) -> None:
        self._state("CAST")
        pause = humanize.sample_pause(self.rng, self.cfg.humanize)
        if pause:
            self._event("humanize", pause_s=round(pause, 3))
            self._nap(pause)
        hold = humanize.press_ms(self.rng, self.cfg.humanize)
        self._hid_call(self.hid.cast, hold)

    def _locate(self, frame: np.ndarray) -> tuple[Box, str] | None:
        self._state("LOCATE")
        r = self.cfg.rules
        box = find_bobber(frame, r.roi, r.colors, r.tolerance, r.search_radius, r.min_area, r.max_area)
        judge_box = None
        judge_present = False
        if self.chain is not None:
            t0 = self._clock()
            answers = self.chain.ask(
                frame,
                {"task": "locate", "cycle": self._cycles},
                [BOBBER_PRESENT, BOBBER_BOX],
                tier="fast",
            )
            elapsed_ms = round((self._clock() - t0) * 1000.0, 1)
            if answers:
                self._event(
                    "judge",
                    stage="locate",
                    latency_ms=elapsed_ms,
                    noul=answers.get(BOBBER_PRESENT.id),
                )
                prob = float(answers.get(BOBBER_PRESENT.id, 0.0))
                threshold = float(getattr(answers, "present_threshold", 0.7))
                judge_present = prob >= threshold
                frac = answers.get(BOBBER_BOX.id)
                if judge_present and frac is not None:
                    judge_box = self._frac_to_box(frac, frame.shape)
                    if box is None:
                        self._record_dataset(frame, judge_box.as_list(), prob)
            elif elapsed_ms >= 0:
                self._event("judge", stage="locate", latency_ms=elapsed_ms, failed=True)

        choice = locate_choice(box, judge_present, judge_box)
        if choice is None:
            self._locate_failures += 1
            self._event("locate", found=False, failures=self._locate_failures)
            return None
        located, source = choice
        self._locate_failures = 0
        self._event("locate", found=True, source=source, box=located.as_list())
        if self.frame_saver is not None:
            self.frame_saver.save(frame, f"locate_{source}")
        return located, source

    def _frac_to_box(self, frac: Sequence[float], shape: Sequence[int]) -> Box:
        h, w = int(shape[0]), int(shape[1])
        x0, y0, x1, y1 = (float(v) for v in frac)
        x0, x1 = sorted((max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))))
        y0, y1 = sorted((max(0.0, min(1.0, y0)), max(0.0, min(1.0, y1))))
        return Box(
            int(round(x0 * (w - 1))),
            int(round(y0 * (h - 1))),
            int(round(x1 * (w - 1))),
            int(round(y1 * (h - 1))),
        )

    def _record_dataset(self, frame: np.ndarray, box: list[int], prob: float) -> None:
        if not self.cfg.dataset.enabled:
            return
        try:
            path = dataset_mod.record_frame(
                self.cfg.dataset.dir,
                frame,
                box=box,
                source="judge",
                noul_prob=prob,
                meta={"cycle": self._cycles},
            )
            self._event("dataset", path=str(path), reason="rule_missed_judge_found")
        except OSError as exc:
            self._event("dataset_error", error=str(exc))

    def _aim(self, box: Box) -> None:
        self._state("AIM")
        x, y = humanize.jitter_in_box(self.rng, box, self.cfg.humanize)
        w, h = self.source.size
        if self.cfg.bot.aim_mode == "homing":
            self._hid_call(self.hid.move_homing, x, y, w, h)
        else:
            ax, ay = frame_to_abs(x, y, w, h)
            self._hid_call(self.hid.move_abs, ax, ay)

    def _monitor(self, box: Box, baseline: np.ndarray, force_audio: bool = False) -> bool:
        source_mode = "audio" if force_audio else self.cfg.bot.bite_source
        roi = self._monitor_roi(box, baseline.shape) if baseline is not None else None
        base = baseline[roi[1]:roi[3], roi[0]:roi[2]] if roi else None
        monitor = None
        if source_mode in {"diff", "either"} and base is not None:
            r = self.cfg.rules
            monitor = BiteMonitor(base, r.pixel_thr, r.ratio_thr, r.p90_thr, r.consecutive)

        self._state("MONITOR", bite_source=source_mode, timeout_s=self.cfg.bot.fishing_timeout_s)
        start = self._clock()
        while self._clock() - start < self.cfg.bot.fishing_timeout_s:
            if self._guard():
                return False
            frame = self.source.read()
            diff_hit = False
            if monitor is not None and roi is not None:
                diff_hit = monitor.update(frame[roi[1]:roi[3], roi[0]:roi[2]])
            audio_hit = bool(self.splash.poll()) if self.splash is not None else False
            if source_mode == "diff":
                hit = diff_hit
            elif source_mode == "audio":
                hit = audio_hit
            else:
                hit = diff_hit or audio_hit
            if hit:
                trigger = "audio" if (audio_hit and source_mode != "diff") else "diff"
                self._event("bite", source=trigger)
                if self.frame_saver is not None:
                    self.frame_saver.save(frame, "bite")
                return True
            self._sleep(self.cfg.bot.monitor_interval_s)
        self._event("bite_timeout")
        return False

    def _reel(self) -> None:
        delay = humanize.sample_delay(self.rng, self.cfg.humanize)
        self._nap(delay)
        self._state("REEL", delay_s=round(delay, 3))
        hold = humanize.press_ms(self.rng, self.cfg.humanize)
        if self.cfg.bot.reel_mode == "interact_key":
            self._hid_call(self.hid.key, self.cfg.bot.interact_key, hold)
        else:
            self._hid_call(self.hid.right_click, hold)

    # ---- 主循环 ----
    def run(self, max_cycles: int | None = None) -> str:
        self._started = self._clock()
        reason: str | None = None
        self._event(
            "start",
            reel_mode=self.cfg.bot.reel_mode,
            bite_source=self.cfg.bot.bite_source,
            max_cycles=max_cycles,
        )
        try:
            ping = self.hid.ping()
            self._event("firmware", reply=ping)
            while True:
                reason = self._guard()
                if reason:
                    break
                if max_cycles is not None and self._cycles >= int(max_cycles):
                    reason = "max_cycles"
                    break
                self._cycles += 1

                self._cast()
                if self._guard():
                    reason = self._guard()
                    break
                self._state("SETTLE")
                self._nap(self.cfg.bot.settle_s)
                if self._guard():
                    reason = self._guard()
                    break

                bite_audio_only = self.cfg.bot.bite_source == "audio"
                located = None
                if not bite_audio_only:
                    frame = self.source.read()
                    located = self._locate(frame)
                    if located is None:
                        if self._locate_failures >= self.cfg.bot.max_locate_failures:
                            reason = "locate_failed"
                            break
                        self._nap(self.cfg.bot.locate_retry_s)
                        continue

                if located is not None:
                    box = located[0]
                else:
                    box = Box(0, 0, 1, 1)

                if self.cfg.bot.reel_mode == "click":
                    self._aim(box)
                    if self._guard():
                        reason = self._guard()
                        break
                    self._nap(self.cfg.bot.aim_settle_ms / 1000.0)
                    self._state("BASELINE")
                    baseline = self.source.read()
                else:
                    # 互动键模式：只定位监控区域，不移动鼠标。
                    self._state("BASELINE")
                    baseline = None if bite_audio_only else self.source.read()
                hooked = self._monitor(box, baseline, force_audio=bite_audio_only)

                if not hooked:
                    if self._guard():
                        reason = self._guard()
                        break
                    self._state("RECAST")
                    continue

                self._reel()
                self._state("LOOT_WAIT")
                self._nap(humanize.sample_delay(self.rng, self.cfg.humanize))
        except KeyboardInterrupt:
            reason = "interrupt"
        except HidHalted:
            reason = "halted"
        except Exception as exc:  # noqa: BLE001 - 任何异常都先释放键鼠
            reason = "error"
            self._event("exception", error=repr(exc))
            log.exception("主循环异常")
        finally:
            self.stop.request(reason or "finished")
            try:
                self.hid.release_all()
            except Exception as exc:  # noqa: BLE001
                self._event("release_failed", error=repr(exc))
            self._event("stop", reason=reason, cycles=self._cycles)
            message = STOP_MESSAGES.get(reason or "", reason or "")
            self._out(f"\n*** {message}（原因: {reason}）***\n")
        return reason or "finished"
