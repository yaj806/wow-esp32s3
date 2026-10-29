"""判定链：能力不满足就跳过，全失败返回 None（由调用方回落规则层）。

防的故障：把文本后端硬塞图像请求，或一个后端失败就整轮抛异常打断钓鱼。
"""

from __future__ import annotations

import numpy as np
import pytest

from fishbot.judge.base import Box, Judge, JudgeError, Noul
from fishbot.judge.chain import JudgeChain


class FakeJudge(Judge):
    def __init__(self, name, answer=None, fail=False, images=False, box=False):
        self.name = name
        self._answer = answer or {}
        self.fail = fail
        self.supports_images = images
        self.supports_box = box
        self.calls = 0

    def ask(self, image, state, questions):
        self.calls += 1
        if self.fail:
            raise JudgeError("boom")
        return {q.id: self._answer[q.id] for q in questions}


Q = [Noul("whisper_visible", "x", "y", "z")]


def test_skips_backend_without_image_support():
    fast = FakeJudge("fast", {"whisper_visible": 0.1}, images=False)
    smart = FakeJudge("smart", {"whisper_visible": 0.9}, images=True)
    chain = JudgeChain(fast=fast, smart=smart)
    got = chain.ask(np.zeros((8, 8, 3), np.uint8), {}, Q, tier="fast_then_smart")
    assert got["whisper_visible"] == 0.9
    assert fast.calls == 0


def test_skips_backend_without_box_support():
    fast = FakeJudge("fast", {"bobber_box": (0.1, 0.1, 0.2, 0.2)}, box=False)
    smart = FakeJudge("smart", {"bobber_box": (0.3, 0.3, 0.4, 0.4)}, box=True)
    chain = JudgeChain(fast=fast, smart=smart)
    got = chain.ask(None, {}, [Box("bobber_box", "x")], tier="fast_then_smart")
    assert got["bobber_box"] == (0.3, 0.3, 0.4, 0.4)
    assert fast.calls == 0


def test_falls_through_on_error():
    fast = FakeJudge("fast", fail=True, images=True)
    smart = FakeJudge("smart", {"whisper_visible": 0.8}, images=True)
    chain = JudgeChain(fast=fast, smart=smart)
    assert chain.ask(None, {}, Q, tier="fast_then_smart")["whisper_visible"] == 0.8
    assert fast.calls == 1 and smart.calls == 1


def test_returns_none_when_all_fail():
    chain = JudgeChain(
        fast=FakeJudge("fast", fail=True), smart=FakeJudge("smart", fail=True)
    )
    assert chain.ask(None, {}, Q, tier="fast_then_smart") is None


def test_tier_selection():
    fast = FakeJudge("fast", {"whisper_visible": 0.1})
    smart = FakeJudge("smart", {"whisper_visible": 0.9})
    chain = JudgeChain(fast=fast, smart=smart)
    assert chain.ask(None, {}, Q, tier="fast")["whisper_visible"] == 0.1
    assert chain.ask(None, {}, Q, tier="smart")["whisper_visible"] == 0.9
    assert smart.calls == 1


def test_unknown_tier_raises():
    with pytest.raises(ValueError):
        JudgeChain().ask(None, {}, Q, tier="nope")
