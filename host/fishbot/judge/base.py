"""判定层调用类型与后端的共享约定。

模型只回答类型化问题；答案结构不符一律 JudgeError，绝不降级成"否"。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np


class JudgeError(RuntimeError):
    """请求失败、超时或答案结构不符。调用方必须回落规则层，不能当作否定。"""


@dataclass(frozen=True)
class Noul:
    id: str
    instructions: str
    criteria_true: str
    criteria_false: str


@dataclass(frozen=True)
class Choice:
    id: str
    instructions: str
    options: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Box:
    id: str
    instructions: str


Question = Noul | Choice | Box


def to_wire(question: Question) -> dict[str, Any]:
    if isinstance(question, Noul):
        return {
            "id": question.id,
            "type": "noul",
            "instructions": question.instructions,
            "criteria_true": question.criteria_true,
            "criteria_false": question.criteria_false,
        }
    if isinstance(question, Choice):
        return {
            "id": question.id,
            "type": "choice",
            "instructions": question.instructions,
            "options": dict(question.options),
        }
    if isinstance(question, Box):
        return {"id": question.id, "type": "box", "instructions": question.instructions}
    raise TypeError(f"未知问题类型: {type(question)!r}")


def _number(value: Any, qid: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JudgeError(f"{qid}: 期望 0–1 的数字，得到 {value!r}")
    f = float(value)
    if not math.isfinite(f) or not 0.0 <= f <= 1.0:
        raise JudgeError(f"{qid}: 概率越界 {f!r}")
    return f


def validate_answers(questions: Sequence[Question], raw: Any) -> dict[str, Any]:
    """按问题类型严格校验并规范化答案。"""
    if not isinstance(raw, dict):
        raise JudgeError(f"答案不是对象: {type(raw).__name__}")
    out: dict[str, Any] = {}
    for q in questions:
        if q.id not in raw:
            raise JudgeError(f"缺少问题 {q.id} 的答案")
        value = raw[q.id]
        if isinstance(q, Noul):
            out[q.id] = _number(value, q.id)
        elif isinstance(q, Choice):
            if not isinstance(value, dict):
                raise JudgeError(f"{q.id}: Choice 答案应为对象")
            expected = set(q.options)
            if set(value) != expected:
                raise JudgeError(f"{q.id}: 选项不符 {sorted(set(value))} != {sorted(expected)}")
            out[q.id] = {name: _number(value[name], f"{q.id}.{name}") for name in expected}
        elif isinstance(q, Box):
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) or len(value) != 4:
                raise JudgeError(f"{q.id}: Box 答案应为 4 个分数")
            out[q.id] = tuple(_number(v, f"{q.id}[{i}]") for i, v in enumerate(value))
    return out


class Judge:
    """后端基类：声明能力，ask 失败必须抛 JudgeError。"""

    name = "judge"
    supports_images = False
    supports_box = False
    supports_choice = True
    present_threshold = 0.7

    def supports(self, questions: Sequence[Question], image: np.ndarray | None = None) -> bool:
        if image is not None and not self.supports_images:
            return False
        if any(isinstance(q, Box) for q in questions) and not self.supports_box:
            return False
        if any(isinstance(q, Choice) for q in questions) and not self.supports_choice:
            return False
        return True

    def ask(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
    ) -> dict[str, Any]:
        raise NotImplementedError


class Answers(dict):
    """判定结果 + 产出它的后端信息（present 阈值、后端名）。

    YOLOE 的检测置信度不是校准概率，阈值不能复用 0.7；调用方从
    `answers.present_threshold` 取值，而不是写死。
    """

    def __init__(self, *args, present_threshold: float = 0.7, judge: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self.present_threshold = float(present_threshold)
        self.judge = judge
