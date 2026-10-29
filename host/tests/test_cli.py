"""CLI 测试：配置模板可加载、各子命令能跑通并输出可读结果。

防的故障：README 里的命令实际跑不起来；probe-judge 需要改代码才能试模型。
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from _frames import draw_bobber, water, write_frame_dir
from _http import serve
from fishbot.cli import main
from fishbot.config import load_config

HERE = Path(__file__).resolve().parents[1]
STATES = {
    "fishing_normal": 0.9,
    "bags_full_message": 0.02,
    "in_combat": 0.02,
    "dialog_or_popup_open": 0.02,
    "disconnected_or_login_screen": 0.02,
    "loading_screen": 0.02,
}


def test_snap_writes_frame(tmp_path):
    write_frame_dir(tmp_path / "frames", [water(seed=1)])
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(
        f'[capture]\nsource = "file:{tmp_path / "frames"}"\n', encoding="utf-8"
    )
    out = tmp_path / "frame.png"
    assert main(["snap", "--config", str(cfg), "--out", str(out)]) == 0
    assert out.exists() and cv2.imread(str(out)) is not None


def test_calibrate_colors_prints_suggestion(tmp_path, capsys):
    frame = water(seed=2)
    draw_bobber(frame, 100, 100, size=10)
    img = tmp_path / "x.png"
    cv2.imwrite(str(img), frame)
    assert main(["calibrate-colors", "--image", str(img), "--box", "85,85,115,115"]) == 0
    out = capsys.readouterr().out
    assert "colors = [" in out and "tolerance = " in out


def test_probe_judge_against_fake_server(tmp_path, capsys):
    answers = {
        "bobber_present": 0.88,
        "bobber_box": [0.4, 0.4, 0.5, 0.5],
        "screen_state": STATES,
        "whisper_visible": 0.03,
        "cursor_on_bobber": 0.6,
    }
    content = "```json\n" + json.dumps(answers) + "\n```"
    with serve(lambda req: (200, {"choices": [{"message": {"content": content}}]})) as (url, reqs):
        cfg = tmp_path / "cfg.toml"
        cfg.write_text(
            "[judge.smart]\n"
            'type = "openai"\n'
            f'base_url = "{url}"\n'
            'model = "local-main"\n'
            "timeout_s = 10\n"
            'extra_body = { reasoning_effort = "none" }\n',
            encoding="utf-8",
        )
        img = tmp_path / "x.png"
        cv2.imwrite(str(img), water())
        code = main(["probe-judge", "--config", str(cfg), "--image", str(img)])
    out = capsys.readouterr().out
    assert code == 0
    assert "bobber_present:" in out and "0.88" in out
    assert "耗时" in out
    assert reqs[0]["json"]["reasoning_effort"] == "none"


def test_run_smoke_capture_file_dry_hid(tmp_path, capsys):
    frames = []
    for i in range(4):
        f = water(seed=i)
        draw_bobber(f, 160, 120, size=7)
        frames.append(f)
    write_frame_dir(tmp_path / "frames", frames)
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(
        "[capture]\n"
        f'source = "file:{tmp_path / "frames"}"\n'
        "[bot]\n"
        "settle_s = 0.0\n"
        "fishing_timeout_s = 0.05\n"
        "monitor_interval_s = 0.002\n"
        "aim_settle_ms = 0\n"
        "[humanize]\n"
        "enabled = false\n"
        "[supervisor]\n"
        "enabled = false\n"
        f'[dataset]\ndir = "{tmp_path / "dataset"}"\n'
        f'[log]\ndir = "{tmp_path / "runs"}"\n',
        encoding="utf-8",
    )
    code = main(
        [
            "run",
            "--config",
            str(cfg),
            "--capture",
            f"file:{tmp_path / 'frames'}",
            "--hid",
            "dry",
            "--max-cycles",
            "2",
        ]
    )
    assert code == 0
    runs = list((tmp_path / "runs").glob("*.jsonl"))
    assert len(runs) == 1
    kinds = [json.loads(x)["kind"] for x in runs[0].read_text(encoding="utf-8").splitlines()]
    assert "state" in kinds and "stop" in kinds


def test_probe_yoloe_prints_detection(monkeypatch, tmp_path, capsys):
    img = water(seed=7)
    draw_bobber(img, 100, 100, size=8)
    prompt = tmp_path / "prompt.png"
    target = tmp_path / "target.png"
    cv2.imwrite(str(prompt), img)
    cv2.imwrite(str(target), img)
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(
        "[judge.yoloe]\n"
        f'weights = "fake.pt"\n'
        f'prompt_image = "{prompt}"\n'
        "prompt_boxes = [[90, 90, 110, 110]]\n"
        'device = "cpu"\n'
        "present_threshold = 0.45\n",
        encoding="utf-8",
    )

    class FakeYoloe:
        def __init__(self, **kw):
            self.kw = kw

        def detections(self, image):
            return [(0.25, 0.30, 0.45, 0.48, 0.77)]

        def __repr__(self):
            return "YoloeJudge(fake.pt, device=cpu)"

    monkeypatch.setattr("fishbot.judge.yoloe.YoloeJudge", FakeYoloe)
    code = main(["probe-yoloe", "--config", str(cfg), "--image", str(target)])
    out = capsys.readouterr().out
    assert code == 0
    assert "box = [0.2500" in out
    assert "confidence = 0.7700" in out
    assert "device = cpu" in out
    assert "耗时" in out
