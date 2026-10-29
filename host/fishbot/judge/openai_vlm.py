"""任意 OpenAI 兼容视觉模型后端（本机 local-main / Ollama / LM Studio / llama.cpp）。

一次请求问完整批问题，只接受严格 JSON；带代码围栏可以剥掉，
但缺字段、类型错、概率越界都算 JudgeError。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Sequence

import numpy as np

from .base import Judge, JudgeError, Question, to_wire, validate_answers
from .systemone import encode_jpeg_b64

_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)

_SYSTEM = (
    "你是《魔兽世界》钓鱼画面的判定器。只输出一个 JSON 对象，不要输出解释或 Markdown。"
    "JSON 的键是问题 id；noul 问题给出 0–1 的概率；choice 问题给出每个选项名到概率的映射；"
    "box 问题给出 [x0, y0, x1, y1] 四个 0–1 的分数。"
)


def strip_fences(text: str) -> str:
    m = _FENCE.search(text)
    return m.group(1).strip() if m else text.strip()


class OpenAIVisionJudge(Judge):
    supports_box = True

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key_env: str | None = None,
        timeout_s: float = 20.0,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self.timeout_s = float(timeout_s)
        self.extra_body = dict(extra_body or {})
        self.supports_images = True
        self.supports_box = True

    @property
    def name(self) -> str:
        return f"openai:{self.model}"

    def __repr__(self) -> str:
        return f"OpenAIVisionJudge({self.model})"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise JudgeError(f"环境变量 {self.api_key_env} 未设置")
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _messages(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
    ) -> list[dict[str, Any]]:
        schema = json.dumps([to_wire(q) for q in questions], ensure_ascii=False, indent=2)
        text = f"游戏状态：{json.dumps(state, ensure_ascii=False)}\n问题：\n{schema}"
        if image is None:
            user_content: Any = text
        else:
            data_url = "data:image/jpeg;base64," + encode_jpeg_b64(image)
            user_content = [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]
        return [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_content},
        ]

    def ask(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(image, state, questions),
            "temperature": 0,
        }
        body.update(self.extra_body)
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=data, headers=self._headers(), method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise JudgeError(f"HTTP {exc.code}") from exc
        except Exception as exc:  # noqa: BLE001
            raise JudgeError(f"请求失败: {exc}") from exc

        try:
            payload = json.loads(raw)
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise JudgeError(f"响应结构不符: {exc}") from exc
        if isinstance(content, list):  # 某些服务返回分段内容
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str):
            raise JudgeError("响应 content 不是文本")

        try:
            answers = json.loads(strip_fences(content))
        except ValueError as exc:
            raise JudgeError(f"模型输出不是 JSON: {exc}") from exc
        return validate_answers(questions, answers)
