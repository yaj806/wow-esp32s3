"""判定链：按层级依次尝试，能力不满足或失败就换下一个。"""

from __future__ import annotations

import logging
from typing import Any, Sequence

import numpy as np

from .base import Answers, Judge, JudgeError, Question

log = logging.getLogger(__name__)

_TIERS = {"fast", "smart", "fast_then_smart"}


class JudgeChain:
    def __init__(self, fast: Judge | None = None, smart: Judge | None = None) -> None:
        self.fast = fast
        self.smart = smart

    def _order(self, tier: str) -> list[Judge]:
        if tier not in _TIERS:
            raise ValueError(f"未知层级 {tier!r}，应为 {sorted(_TIERS)}")
        if tier == "fast":
            return [j for j in (self.fast,) if j is not None]
        if tier == "smart":
            return [j for j in (self.smart,) if j is not None]
        return [j for j in (self.fast, self.smart) if j is not None]

    def ask(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
        tier: str = "fast_then_smart",
    ) -> dict[str, Any] | None:
        for judge in self._order(tier):
            if not judge.supports(questions, image):
                log.info("judge %s 不满足能力要求，跳过", judge.name)
                continue
            try:
                result = judge.ask(image, state, questions)
                return Answers(
                    result,
                    present_threshold=getattr(judge, "present_threshold", 0.7),
                    judge=judge.name,
                )
            except JudgeError as exc:
                log.warning("judge %s 失败: %s", judge.name, exc)
                continue
            except Exception as exc:  # noqa: BLE001 - 后端实现错误也不能打断主流程
                log.warning("judge %s 异常: %s", judge.name, exc)
                continue
        return None
