"""决定层：模型给概率，真值表在代码里。可单测，不依赖任何模型。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Mapping

from .rules import Box

log = logging.getLogger(__name__)

YES_THR = 0.7
NO_THR = 0.3

# 顺序即优先级：掉线最先，私聊最后。
STOP_STATES = (
    "disconnected_or_login_screen",
    "in_combat",
    "bags_full_message",
    "dialog_or_popup_open",
)
REASONS = {
    "disconnected_or_login_screen": "disconnected",
    "in_combat": "in_combat",
    "bags_full_message": "bags_full",
    "dialog_or_popup_open": "dialog",
}


@dataclass(frozen=True)
class Action:
    stop: bool
    reason: str | None = None


CONTINUE = Action(False, None)


def supervise(
    rule_signals: Mapping[str, bool],
    judge_answers: Mapping[str, Any] | None,
    yes_thr: float = YES_THR,
    no_thr: float = NO_THR,
) -> Action:
    """规则优先；judge 缺失或失败时只看规则。"""
    if rule_signals.get("whisper"):
        return Action(True, "whisper")
    if rule_signals.get("frozen"):
        return Action(True, "frozen")
    if not judge_answers:
        return CONTINUE

    state = judge_answers.get("screen_state")
    if isinstance(state, Mapping):
        for option in STOP_STATES:
            prob = _prob(state.get(option))
            if prob is None:
                continue
            if prob >= yes_thr:
                return Action(True, REASONS[option])
            if prob > no_thr:
                log.info("uncertain: screen_state.%s=%.2f", option, prob)

    whisper = _prob(judge_answers.get("whisper_visible"))
    if whisper is not None:
        if whisper >= yes_thr:
            return Action(True, "whisper")
        if whisper > no_thr:
            log.info("uncertain: whisper_visible=%.2f", whisper)
    return CONTINUE


def _prob(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def locate_choice(
    rule_box: Box | None,
    judge_present: bool,
    judge_box: Box | None,
) -> tuple[Box, str] | None:
    """规则命中直接用规则；否则用 judge 的框。"""
    if rule_box is not None:
        return rule_box, "rule"
    if judge_present and judge_box is not None:
        return judge_box, "judge"
    return None
