"""OpenAI 兼容视觉后端测试：代码围栏、严格结构、extra_body 透传。

防的故障：本机模型爱输出 ```json 围栏和多余解释；如果把解析失败当成
"没有异常"，监督器会漏掉私聊与掉线。
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from _http import serve
from fishbot.judge.base import Choice, JudgeError, Noul
from fishbot.judge.openai_vlm import OpenAIVisionJudge
from fishbot.questions import SCREEN_STATE, WHISPER_VISIBLE


def reply(content: str):
    return lambda req: (200, {"choices": [{"message": {"content": content}}]})


def make(url, **kw):
    return OpenAIVisionJudge(url, "local-main", timeout_s=3, **kw)


def test_fenced_json_is_parsed_and_extra_body_merged():
    answers = {
        "whisper_visible": 0.05,
        "screen_state": {
            "fishing_normal": 0.85,
            "bags_full_message": 0.03,
            "in_combat": 0.03,
            "dialog_or_popup_open": 0.03,
            "disconnected_or_login_screen": 0.03,
            "loading_screen": 0.03,
        },
    }
    content = "```json\n" + json.dumps(answers) + "\n```"
    with serve(reply(content)) as (url, requests):
        judge = make(url, extra_body={"reasoning_effort": "none"})
        img = np.full((32, 32, 3), 90, dtype=np.uint8)
        got = judge.ask(img, {"fps": 60}, [WHISPER_VISIBLE, SCREEN_STATE])

    assert got["whisper_visible"] == pytest.approx(0.05)
    body = requests[0]["json"]
    assert requests[0]["path"] == "/chat/completions"
    assert body["reasoning_effort"] == "none"
    user = body["messages"][1]["content"]
    assert user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert user[0]["text"].count("whisper_visible") == 1


def test_missing_field_raises():
    content = json.dumps({"whisper_visible": 0.2})
    with serve(reply(content)) as (url, _):
        with pytest.raises(JudgeError):
            make(url).ask(None, {}, [WHISPER_VISIBLE, Noul("extra", "x", "y", "z")])


def test_wrong_type_raises():
    content = json.dumps({"whisper_visible": "yes"})
    with serve(reply(content)) as (url, _):
        with pytest.raises(JudgeError):
            make(url).ask(None, {}, [WHISPER_VISIBLE])


def test_choice_missing_option_raises():
    content = json.dumps({"screen_state": {"fishing_normal": 0.9}})
    with serve(reply(content)) as (url, _):
        with pytest.raises(JudgeError):
            make(url).ask(None, {}, [SCREEN_STATE])


def test_non_json_content_raises():
    with serve(reply("看起来在钓鱼")) as (url, _):
        with pytest.raises(JudgeError):
            make(url).ask(None, {}, [WHISPER_VISIBLE])


def test_http_error_raises():
    with serve(lambda req: (502, {"error": "bad gateway"})) as (url, _):
        with pytest.raises(JudgeError):
            make(url).ask(None, {}, [WHISPER_VISIBLE])


def test_choice_type_exported():
    assert isinstance(SCREEN_STATE, Choice)
