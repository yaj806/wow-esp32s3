"""日志测试：每次运行一个 JSONL，截图默认关闭且有上限。

防的故障：原版每次循环存图导致磁盘无限增长（fish.py:153）；
日志缺停止原因导致事后无法判断为什么停手。
"""

from __future__ import annotations

import json

import numpy as np

from fishbot.log import FrameSaver, JsonlLogger, open_run_log


def test_jsonl_events_roundtrip(tmp_path):
    path = tmp_path / "run.jsonl"
    log = JsonlLogger(path)
    log.event("state", name="CAST", cycle=1)
    log.event("stop", reason="whisper", message="有人私聊你，已停手")
    log.close()
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [x["kind"] for x in lines] == ["state", "stop"]
    assert lines[0]["cycle"] == 1
    assert lines[1]["reason"] == "whisper"
    assert "time" in lines[0]


def test_open_run_log_creates_timestamped_file(tmp_path):
    log = open_run_log(tmp_path)
    log.event("state", name="CAST")
    log.close()
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1
    assert files[0].stem.count("-") >= 2


def test_frame_saver_disabled_writes_nothing(tmp_path):
    saver = FrameSaver(tmp_path, enabled=False, max_frames=3)
    assert saver.save(np.zeros((4, 4, 3), np.uint8), "locate") is None
    assert list(tmp_path.rglob("*.png")) == []


def test_frame_saver_has_cap(tmp_path):
    saver = FrameSaver(tmp_path, enabled=True, max_frames=2)
    frame = np.zeros((4, 4, 3), np.uint8)
    assert saver.save(frame, "a") is not None
    assert saver.save(frame, "b") is not None
    assert saver.save(frame, "c") is None
    assert len(list(tmp_path.rglob("*.png"))) == 2
