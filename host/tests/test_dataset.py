"""数据集与重标定测试。

防的故障：规则漏掉的浮标没有被记下来，颜色参数永远无法从真实画面迭代；
或者 recalibrate 给出比旧参数更差的新参数却照样输出。
"""

from __future__ import annotations

import json

import cv2

from _frames import draw_bobber, water
from fishbot.config import Config
from fishbot.dataset import load_samples, recalibrate, record_frame

NEW_COLORS = ("#803020", "#203080")


def make_samples(root, n=5):
    frames = []
    for i in range(n):
        frame = water(seed=100 + i)
        draw_bobber(frame, 60 + i * 30, 80, size=6, color1=NEW_COLORS[0], color2=NEW_COLORS[1])
        record_frame(
            root,
            frame,
            box=[60 + i * 30 - 7, 73, 60 + i * 30 + 7, 87],
            source="judge",
            noul_prob=0.9,
            meta={"case": i},
        )
        frames.append(frame)
    return frames


def test_record_and_load_roundtrip(tmp_path):
    make_samples(tmp_path, n=2)
    jsonl = list(tmp_path.glob("*/*.jsonl"))
    assert len(jsonl) == 1
    line = json.loads(jsonl[0].read_text(encoding="utf-8").splitlines()[0])
    assert line["source"] == "judge"
    assert line["noul_prob"] == 0.9
    assert len(line["box"]) == 4
    assert list(tmp_path.glob("*/*.png"))

    samples = load_samples(tmp_path)
    assert len(samples) == 2
    assert samples[0].image is not None and samples[0].image.shape[2] == 3


def test_recalibrate_finds_better_colors(tmp_path):
    make_samples(tmp_path, n=5)
    cfg = Config()  # 旧参数：原版颜色 #2A130F / #14172A
    result = recalibrate(tmp_path, cfg)
    assert result.sample_count == 5
    assert result.old_rate == 0.0
    assert result.new_rate >= result.old_rate
    assert result.new_rate >= 0.9
    assert len(result.colors) == 2
    assert all(c.startswith("#") and len(c) == 7 for c in result.colors)
    text = result.as_config_snippet()
    assert "colors" in text and "tolerance" in text


def test_recalibrate_with_no_samples_is_safe(tmp_path):
    result = recalibrate(tmp_path, Config())
    assert result.sample_count == 0
    assert result.new_rate == 0.0
