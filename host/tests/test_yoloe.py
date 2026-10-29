"""YOLOE 视觉提示后端：注入假预测器，不依赖 ultralytics 与权重文件。

防的故障：把检测置信度当校准概率（0.7 阈值会永远不触发）；
把不支持 Choice 的后端塞进监督链，导致整条链被跳过或抛错。
"""

from __future__ import annotations

import subprocess
import sys

import numpy as np
import pytest

from fishbot.judge.base import Answers, Choice, JudgeError, Noul
from fishbot.judge.chain import JudgeChain
from fishbot.judge.yoloe import YoloeJudge
from fishbot.questions import BOBBER_BOX, BOBBER_PRESENT, SCREEN_STATE, WHISPER_VISIBLE

IMG = np.zeros((100, 200, 3), np.uint8)


def fake_predict(dets):
    return lambda image: list(dets)


def make(dets, threshold=0.5):
    return YoloeJudge(
        weights="fake.pt",
        prompt_image="fake.png",
        prompt_boxes=[[1, 2, 3, 4]],
        present_threshold=threshold,
        predictor=fake_predict(dets),
    )


def test_present_is_best_detection_confidence():
    judge = make([(0.1, 0.1, 0.2, 0.2, 0.4), (0.4, 0.3, 0.6, 0.5, 0.93)])
    answers = judge.ask(IMG, {}, [BOBBER_PRESENT, BOBBER_BOX])
    assert answers["bobber_present"] == pytest.approx(0.93)
    assert answers["bobber_box"] == pytest.approx((0.4, 0.3, 0.6, 0.5))
    assert judge.present_threshold == 0.5


def test_no_detection_answers_zero():
    judge = make([])
    answers = judge.ask(IMG, {}, [BOBBER_PRESENT, BOBBER_BOX])
    assert answers["bobber_present"] == 0.0
    assert answers["bobber_box"] == (0.0, 0.0, 0.0, 0.0)


def test_choice_is_unsupported_and_chain_skips_to_smart():
    judge = make([(0, 0, 1, 1, 0.9)])

    class Smart:
        name = "smart"
        supports_images = True
        supports_box = True
        supports_choice = True
        present_threshold = 0.7

        def supports(self, questions, image=None):
            return True

        def ask(self, image, state, questions):
            return {
                SCREEN_STATE.id: {
                    "fishing_normal": 0.9,
                    "bags_full_message": 0.02,
                    "in_combat": 0.02,
                    "dialog_or_popup_open": 0.02,
                    "disconnected_or_login_screen": 0.02,
                    "loading_screen": 0.02,
                },
                WHISPER_VISIBLE.id: 0.01,
            }

    chain = JudgeChain(fast=judge, smart=Smart())
    got = chain.ask(IMG, {}, [SCREEN_STATE, WHISPER_VISIBLE], tier="fast_then_smart")
    assert got["screen_state"]["fishing_normal"] == pytest.approx(0.9)
    assert isinstance(got, Answers)


def test_direct_choice_question_raises():
    with pytest.raises(JudgeError):
        make([]).ask(IMG, {}, [Choice("screen_state", "x", {"a": "b"})])


def test_answers_carry_present_threshold():
    judge = make([(0, 0, 1, 1, 0.8)], threshold=0.35)
    chain = JudgeChain(fast=judge)
    got = chain.ask(IMG, {}, [BOBBER_PRESENT], tier="fast")
    assert got.present_threshold == 0.35
    assert got.judge == "yoloe"


def test_import_does_not_require_ultralytics():
    code = "import sys, fishbot.judge.yoloe; print('ultralytics' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "False"
