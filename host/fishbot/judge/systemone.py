"""TypeSafe System One 形状的后端（兼容 Jev 云端与本地 Kev/Laya 类服务）。

不打印、不落盘 API key；没有密钥时在发请求前就失败。
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Sequence

import cv2
import numpy as np

from .base import Judge, JudgeError, Question, to_wire, validate_answers


def encode_jpeg_b64(image: np.ndarray) -> str:
    ok, buf = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise JudgeError("帧编码 JPEG 失败")
    return base64.b64encode(buf.tobytes()).decode("ascii")


class SystemOneJudge(Judge):
    supports_box = True

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key_env: str | None,
        supports_images: bool,
        supports_box: bool,
        timeout_s: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self.supports_images = bool(supports_images)
        self.supports_box = bool(supports_box)
        self.timeout_s = float(timeout_s)

    @property
    def name(self) -> str:
        return f"systemone:{self.model}"

    def repr(self) -> str:
        return f"SystemOneJudge({self.model}, images={self.supports_images}, box={self.supports_box})"

    def __repr__(self) -> str:  # 不包含密钥
        return self.repr()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise JudgeError(f"环境变量 {self.api_key_env} 未设置（不做无密钥的云端调用）")
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def ask(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
    ) -> dict[str, Any]:
        if image is not None and not self.supports_images:
            raise JudgeError(f"{self.name} 不支持图像")
        if any(q.__class__.__name__ == "Box" for q in questions) and not self.supports_box:
            raise JudgeError(f"{self.name} 不支持 Box")

        headers = self._headers()
        state_wire: dict[str, Any] = dict(state)
        body: dict[str, Any] = {
            "model": self.model,
            "state": state_wire,
            "questions": [to_wire(q) for q in questions],
        }
        if image is not None:
            ref = "asset:frame"
            state_wire["image"] = ref
            body["assets"] = {ref: {"mime_type": "image/jpeg", "data": encode_jpeg_b64(image)}}
            headers["TypeSafe-Danger-Zone-Images"] = "true"

        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/v1/systemone", data=data, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise JudgeError(f"HTTP {exc.code}") from exc
        except Exception as exc:  # noqa: BLE001 - 超时/连接失败
            raise JudgeError(f"请求失败: {exc}") from exc

        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise JudgeError(f"响应不是 JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise JudgeError("响应不是对象")
        answers = payload.get("answers", payload.get("results", payload))
        if not isinstance(answers, dict):
            raise JudgeError("响应缺少 answers")
        subset = {q.id: answers.get(q.id) for q in questions}
        return validate_answers(questions, subset)
