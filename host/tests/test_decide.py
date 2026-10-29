"""决定层的真值表：模型给概率，代码做决定。

防的故障：把"未定"当"安全"继续钓、把私聊概率 0.69 当没发生、
或者 judge 失败时误停。
"""

from __future__ import annotations

import pytest

from fishbot.decide import Action, locate_choice, supervise
from fishbot.rules import Box

STATES = [
    "fishing_normal",
    "bags_full_message",
    "in_combat",
    "dialog_or_popup_open",
    "disconnected_or_login_screen",
    "loading_screen",
]


def state_answer(**kw):
    whisper = kw.pop("whisper_visible", 0.01)
    base = {name: 0.02 for name in STATES}
    base.update(kw)
    return {"screen_state": base, "whisper_visible": whisper}


def test_rule_whisper_stops():
    assert supervise({"whisper": True, "frozen": False}, None) == Action(True, "whisper")


def test_rule_frozen_stops():
    assert supervise({"whisper": False, "frozen": True}, None) == Action(True, "frozen")


def test_no_signals_continues():
    assert supervise({"whisper": False, "frozen": False}, None) == Action(False, None)


@pytest.mark.parametrize(
    "option, reason",
    [
        ("disconnected_or_login_screen", "disconnected"),
        ("in_combat", "in_combat"),
        ("bags_full_message", "bags_full"),
        ("dialog_or_popup_open", "dialog"),
    ],
)
def test_each_stop_option_at_threshold(option, reason):
    assert supervise({"whisper": False, "frozen": False}, state_answer(**{option: 0.7})) == Action(
        True, reason
    )


def test_fishing_normal_continues():
    assert supervise({"whisper": False, "frozen": False}, state_answer(fishing_normal=0.95)) == Action(
        False, None
    )


def test_whisper_judge_stops():
    assert supervise(
        {"whisper": False, "frozen": False}, state_answer(whisper_visible=0.8)
    ) == Action(True, "whisper")


def test_uncertain_band_continues_and_logs(caplog):
    ans = state_answer(in_combat=0.5)
    with caplog.at_level("INFO", logger="fishbot.decide"):
        action = supervise({"whisper": False, "frozen": False}, ans)
    assert action == Action(False, None)
    assert "uncertain" in caplog.text


def test_no_band_is_not_uncertain(caplog):
    with caplog.at_level("INFO", logger="fishbot.decide"):
        supervise({"whisper": False, "frozen": False}, state_answer(in_combat=0.2))
    assert "uncertain" not in caplog.text


def test_rule_wins_before_judge():
    ans = state_answer(fishing_normal=0.99)
    assert supervise({"whisper": True, "frozen": False}, ans) == Action(True, "whisper")


def test_locate_choice_prefers_rule():
    rule_box = Box(10, 10, 20, 20)
    judge_box = Box(1, 2, 3, 4)
    assert locate_choice(rule_box, True, judge_box) == (rule_box, "rule")


def test_locate_choice_uses_judge_when_rule_missing():
    judge_box = Box(1, 2, 3, 4)
    assert locate_choice(None, True, judge_box) == (judge_box, "judge")


def test_locate_choice_none():
    assert locate_choice(None, False, None) is None
    assert locate_choice(None, True, None) is None
