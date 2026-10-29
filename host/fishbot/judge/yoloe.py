"""YOLOE 视觉提示后端（可选依赖 ultralytics，extra `vision`）。

给一张参考截图和浮标框，不训练，直接在新画面上找相似目标。
只回答 BOBBER_PRESENT / BOBBER_BOX；检测置信度不是校准概率，
present 阈值单独配置，不复用 0.7。
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

import cv2
import numpy as np

from ..questions import BOBBER_BOX, BOBBER_PRESENT
from .base import Box, Judge, JudgeError, Noul, Question

Detection = tuple[float, float, float, float, float]


def _build_predictor(
    weights: str,
    prompt_image_path: str,
    prompt_boxes: Sequence[Sequence[float]],
    conf: float,
    device: str,
) -> Callable[[np.ndarray], list[Detection]]:
    prompt_image = cv2.imread(str(prompt_image_path))
    if prompt_image is None:
        raise JudgeError(f"读不到视觉提示参考图: {prompt_image_path}")
    state: dict[str, Any] = {}

    def predict(image: np.ndarray) -> list[Detection]:
        try:
            from ultralytics import YOLOE
        except Exception as exc:  # noqa: BLE001 - 缺依赖时给可操作的提示
            raise JudgeError("需要安装 ultralytics：pip install -e '.[vision]'") from exc
        model = state.get("model")
        if model is None:
            model = YOLOE(str(weights))
            state["model"] = model
        prompts = {
            "bboxes": np.asarray(prompt_boxes, dtype=np.float32),
            "cls": np.zeros(len(prompt_boxes), dtype=np.int64),
        }
        results = model.predict(
            source=image,
            visual_prompts=prompts,
            refer_image=prompt_image,
            conf=float(conf),
            device=device,
            verbose=False,
        )
        h, w = image.shape[:2]
        out: list[Detection] = []
        if not results:
            return out
        boxes = results[0].boxes
        if boxes is None or len(boxes) == 0:
            return out
        for xyxy, score in zip(boxes.xyxy.cpu().numpy(), boxes.conf.cpu().numpy()):
            x0, y0, x1, y1 = (float(v) for v in xyxy)
            out.append((x0 / w, y0 / h, x1 / w, y1 / h, float(score)))
        return out

    return predict


class YoloeJudge(Judge):
    name = "yoloe"
    supports_images = True
    supports_box = True
    supports_choice = False

    def __init__(
        self,
        weights: str,
        prompt_image: str,
        prompt_boxes: Sequence[Sequence[float]],
        conf: float = 0.25,
        device: str = "cpu",
        present_threshold: float = 0.5,
        predictor: Callable[[np.ndarray], list[Detection]] | None = None,
    ) -> None:
        if not prompt_boxes:
            raise JudgeError("YOLOE 需要至少一个视觉提示框")
        self.weights = weights
        self.prompt_image = prompt_image
        self.prompt_boxes = [list(map(float, box)) for box in prompt_boxes]
        self.conf = float(conf)
        self.device = device
        self.present_threshold = float(present_threshold)
        self._predict = predictor or _build_predictor(
            weights, prompt_image, self.prompt_boxes, self.conf, device
        )

    def __repr__(self) -> str:
        return f"YoloeJudge({self.weights}, device={self.device})"

    def detections(self, image: np.ndarray) -> list[Detection]:
        return self._predict(image)

    def ask(
        self,
        image: np.ndarray | None,
        state: dict[str, Any],
        questions: Sequence[Question],
    ) -> dict[str, Any]:
        if image is None:
            raise JudgeError("YoloeJudge 必须给图像")
        dets = self.detections(image)
        best = max(dets, key=lambda d: d[4]) if dets else (0.0, 0.0, 0.0, 0.0, 0.0)
        answers: dict[str, Any] = {}
        for q in questions:
            if isinstance(q, Noul) and q.id == BOBBER_PRESENT.id:
                answers[q.id] = float(best[4])
            elif isinstance(q, Box) and q.id == BOBBER_BOX.id:
                answers[q.id] = tuple(float(v) for v in best[:4])
            else:
                raise JudgeError(f"YoloeJudge 只回答浮标问题，不支持 {q.id}")
        return answers
