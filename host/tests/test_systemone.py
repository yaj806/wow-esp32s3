"""快速判定后端（TypeSafe System One 形状）的协议测试。

假 HTTP 服务校验请求体：assets 里有 JPEG、state 用引用串指代、
questions 是类型化列表、图像请求头存在。所有失败必须抛 JudgeError，
因为把失败当成"没有私聊"会让人物顶着别人的密语继续钓鱼。
"""

from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from _http import serve
from fishbot.judge.base import Box, Choice, JudgeError, Noul
from fishbot.judge.systemone import SystemOneJudge
from fishbot.questions import BOBBER_BOX, BOBBER_PRESENT, SCREEN_STATE


def frame() -> np.ndarray:
    return np.full((48, 64, 3), 128, dtype=np.uint8)


def test_request_structure_and_answer_parsing():
    answers = {
        "bobber_present": 0.91,
        "bobber_box": [0.1, 0.2, 0.3, 0.4],
        "screen_state": {
            "fishing_normal": 0.9,
            "bags_full_message": 0.02,
            "in_combat": 0.02,
            "dialog_or_popup_open": 0.02,
            "disconnected_or_login_screen": 0.02,
            "loading_screen": 0.02,
        },
    }
    with serve(lambda req: (200, {"answers": answers})) as (url, requests):
        judge = SystemOneJudge(
            base_url=url,
            model="fake-systemone",
            api_key_env=None,
            supports_images=True,
            supports_box=True,
            timeout_s=3,
        )
        got = judge.ask(frame(), {"note": "x"}, [BOBBER_PRESENT, BOBBER_BOX, SCREEN_STATE])

    assert got["bobber_present"] == pytest.approx(0.91)
    assert got["bobber_box"] == pytest.approx((0.1, 0.2, 0.3, 0.4))

    req = requests[0]
    assert req["path"] == "/v1/systemone"
    body = req["json"]
    assert body["model"] == "fake-systemone"
    assert body["state"]["note"] == "x"
    ref = body["state"]["image"]
    asset = body["assets"][ref]
    raw = base64.b64decode(asset["data"])
    assert raw[:2] == b"\xff\xd8", "应该是 JPEG"
    lower_headers = {k.lower(): v for k, v in req["headers"].items()}
    assert lower_headers["typesafe-danger-zone-images"] == "true"
    assert [q["id"] for q in body["questions"]] == [
        "bobber_present",
        "bobber_box",
        "screen_state",
    ]
    assert body["questions"][0]["type"] == "noul"
    assert body["questions"][1]["type"] == "box"
    assert body["questions"][2]["type"] == "choice"


def test_http_500_raises_judge_error():
    with serve(lambda req: (500, {"error": "boom"})) as (url, _):
        judge = SystemOneJudge(url, "m", None, True, True, 3)
        with pytest.raises(JudgeError):
            judge.ask(None, {}, [BOBBER_PRESENT])


def test_timeout_raises_judge_error():
    with serve(lambda req: (200, {}), delay=1.0) as (url, _):
        judge = SystemOneJudge(url, "m", None, False, False, 0.2)
        with pytest.raises(JudgeError):
            judge.ask(None, {}, [BOBBER_PRESENT])


def test_malformed_json_raises_judge_error():
    with serve(lambda req: (200, "not json")) as (url, _):
        judge = SystemOneJudge(url, "m", None, False, False, 3)
        with pytest.raises(JudgeError):
            judge.ask(None, {}, [BOBBER_PRESENT])


def test_missing_answer_raises_judge_error():
    with serve(lambda req: (200, {"answers": {"bobber_present": 0.5}})) as (url, _):
        judge = SystemOneJudge(url, "m", None, False, False, 3)
        with pytest.raises(JudgeError):
            judge.ask(None, {}, [BOBBER_PRESENT, Noul("other", "x", "y", "z")])


def test_api_key_env_is_read_but_never_required_when_unset(monkeypatch):
    monkeypatch.setenv("FAKE_JUDGE_KEY", "secret-value")
    seen = {}

    def responder(req):
        seen.update(req["headers"])
        return 200, {"answers": {"bobber_present": 0.8}}

    with serve(responder) as (url, _):
        judge = SystemOneJudge(url, "m", "FAKE_JUDGE_KEY", False, False, 3)
        judge.ask(None, {}, [BOBBER_PRESENT])
        assert judge.repr() == "SystemOneJudge(m, images=False, box=False)"

    assert seen.get("Authorization") == "Bearer secret-value"


def test_missing_api_key_env_raises_before_request(monkeypatch):
    monkeypatch.delenv("MISSING_KEY_ENV", raising=False)
    with serve(lambda req: (200, {})) as (url, requests):
        judge = SystemOneJudge(url, "m", "MISSING_KEY_ENV", False, False, 3)
        with pytest.raises(JudgeError):
            judge.ask(None, {}, [BOBBER_PRESENT])
        assert requests == []
