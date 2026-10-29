"""主流程测试：完整跑循环、judge 补位、监督停手、运行时长、模式校验。

防的故障：
- 规则漏掉浮标后直接空转到超时（应该用 judge 框并写入数据集）；
- 监督器喊停后没有释放键鼠；
- max_runtime 不生效，人回来了脚本还在抛竿；
- interact_key 模式没音频也能启动（会盲等 17 秒）。
"""

from __future__ import annotations

import random

import numpy as np
import pytest

from _frames import draw_bobber, write_frame_dir, water
from fishbot import bot as bot_mod
from fishbot.bot import Bot, StopSignal
from fishbot.capture import FileSource
from fishbot.config import Config, ConfigError
from fishbot.hid import DryHid, frame_to_abs
from fishbot.supervisor import Supervisor


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def clock(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class FakeChain:
    def __init__(self, answers):
        self.answers = answers
        self.calls = 0

    def ask(self, image, state, questions, tier="fast_then_smart"):
        self.calls += 1
        return {k: v for k, v in self.answers.items()}


class StubSource:
    size = (320, 240)

    def read(self):
        return water()

    def latest(self):
        return water()

    def close(self):
        pass


def fast_cfg(**bot_kw) -> Config:
    cfg = Config()
    cfg.humanize.enabled = False
    cfg.bot.settle_s = 0.0
    cfg.bot.monitor_interval_s = 0.002
    cfg.bot.fishing_timeout_s = 0.08
    cfg.bot.aim_settle_ms = 0
    cfg.dataset.enabled = False
    for k, v in bot_kw.items():
        setattr(cfg.bot, k, v)
    return cfg


def bobber_frames(tmp_path, n=4):
    frames = []
    for i in range(n):
        f = water(seed=i)
        draw_bobber(f, 160, 120, size=7)
        frames.append(f)
    write_frame_dir(tmp_path, frames)
    return frames


def test_full_cycles_command_sequence(tmp_path):
    bobber_frames(tmp_path)
    src = FileSource(tmp_path)
    hid = DryHid()
    cfg = fast_cfg()
    bot = Bot(cfg, src, hid, rng=random.Random(1), out=lambda s: None)
    reason = bot.run(max_cycles=2)
    assert reason == "max_cycles"
    cmds = hid.commands
    assert cmds[0] == "p"
    assert cmds[-1] == "s"
    assert cmds.count("c,85") == 2
    assert sum(1 for c in cmds if c.startswith("a,")) == 2
    ax, ay = frame_to_abs(160, 120, 320, 240)
    assert f"a,{ax},{ay}" in cmds
    assert "r" not in cmds and not any(c.startswith("r,") for c in cmds)


def test_judge_fills_missing_rule_box_and_records_dataset(tmp_path):
    frames = [water(seed=5) for _ in range(3)]  # 没有浮标颜色
    write_frame_dir(tmp_path / "frames", frames)
    chain = FakeChain({"bobber_present": 0.93, "bobber_box": (0.4, 0.3, 0.6, 0.5)})
    cfg = fast_cfg()
    cfg.dataset.enabled = True
    cfg.dataset.dir = str(tmp_path / "dataset")
    hid = DryHid()
    bot = Bot(
        cfg,
        FileSource(tmp_path / "frames"),
        hid,
        chain=chain,
        rng=random.Random(2),
        out=lambda s: None,
    )
    bot.run(max_cycles=1)
    assert chain.calls == 1
    assert any(c.startswith("a,") for c in hid.commands)
    assert list((tmp_path / "dataset").glob("*/*.png")), "规则漏掉的帧必须进数据集"
    assert list((tmp_path / "dataset").glob("*/index.jsonl"))


def test_supervisor_whisper_stops_and_releases(tmp_path):
    frames = [water(seed=6)]
    write_frame_dir(tmp_path, frames)
    src = FileSource(tmp_path)
    stop = StopSignal()
    chain = FakeChain(
        {
            "screen_state": {
                "fishing_normal": 0.02,
                "bags_full_message": 0.02,
                "in_combat": 0.02,
                "dialog_or_popup_open": 0.02,
                "disconnected_or_login_screen": 0.02,
                "loading_screen": 0.02,
            },
            "whisper_visible": 0.95,
        }
    )
    sup = Supervisor(src, fast_cfg(), chain=chain, stop=stop)
    assert sup.step() == "whisper"
    assert stop.reason == "whisper"

    hid = DryHid()
    bot = Bot(fast_cfg(), src, hid, stop=stop, rng=random.Random(3), out=lambda s: None)
    assert bot.run(max_cycles=5) == "whisper"
    assert hid.commands[-1] == "s"


def test_max_runtime_stops_with_fake_clock(tmp_path):
    bobber_frames(tmp_path)
    cfg = fast_cfg()
    cfg.bot.settle_s = 1.0
    cfg.bot.max_runtime_min = 0.01  # 0.6 秒
    ft = FakeClock()
    hid = DryHid()
    bot = Bot(
        cfg,
        FileSource(tmp_path),
        hid,
        rng=random.Random(4),
        clock=ft.clock,
        sleep=ft.sleep,
        out=lambda s: None,
    )
    assert bot.run(max_cycles=5) == "max_runtime"
    assert hid.commands == ["p", "c,85", "s"]



def bite_frames(tmp_path):
    from _frames import draw_splash, draw_bobber

    base = water(seed=10)
    draw_bobber(base, 160, 120, size=7)
    frames = [base, base.copy()]
    for i in range(2):
        f = base.copy()
        draw_splash(f, 160, 120, radius=60)
        frames.append(f)
    write_frame_dir(tmp_path, frames)
    return frames


def test_interact_key_with_diff_needs_no_audio_and_skips_aim(tmp_path):
    bite_frames(tmp_path)
    cfg = fast_cfg(reel_mode="interact_key", bite_source="diff", interact_key="e")
    cfg.audio.enabled = False
    hid = DryHid()
    bot = Bot(cfg, FileSource(tmp_path), hid, rng=random.Random(21), out=lambda s: None)
    assert bot.run(max_cycles=1) == "max_cycles"
    assert not any(c.startswith("a,") for c in hid.commands), "互动键模式不应移动鼠标"
    assert "k,e,85" in hid.commands
    assert hid.commands[-1] == "s"


def test_interact_key_with_audio_but_no_library_is_config_error(monkeypatch):
    cfg = fast_cfg(reel_mode="interact_key", bite_source="audio")
    cfg.audio.enabled = True
    monkeypatch.setattr(bot_mod.audio_mod, "available", lambda: False)
    with pytest.raises(ConfigError):
        Bot(cfg, StubSource(), DryHid(), out=lambda s: None)


def test_click_mode_with_audio_only_is_config_error(monkeypatch):
    cfg = fast_cfg(bite_source="audio")
    cfg.audio.enabled = True
    monkeypatch.setattr(bot_mod.audio_mod, "available", lambda: True)
    with pytest.raises(ConfigError):
        Bot(cfg, StubSource(), DryHid(), out=lambda s: None)


def test_judge_present_threshold_comes_from_answers(tmp_path):
    """YOLOE 置信度不是校准概率：0.6 在阈值为 0.5 时也应算命中。"""
    from fishbot.judge.base import Answers

    frames = [water(seed=30) for _ in range(3)]
    write_frame_dir(tmp_path, frames)

    class LowConfChain:
        def ask(self, image, state, questions, tier="fast_then_smart"):
            return Answers(
                {"bobber_present": 0.6, "bobber_box": (0.4, 0.3, 0.6, 0.5)},
                present_threshold=0.5,
                judge="yoloe",
            )

    cfg = fast_cfg()
    cfg.dataset.enabled = False
    hid = DryHid()
    bot = Bot(cfg, FileSource(tmp_path), hid, chain=LowConfChain(), rng=random.Random(31), out=lambda s: None)
    bot.run(max_cycles=1)
    assert any(c.startswith("a,") for c in hid.commands)
