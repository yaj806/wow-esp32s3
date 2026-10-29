"""采集源测试：离线开发靠文件源，行为必须可预测（排序、循环）。

防的故障：图片目录顺序随机导致测试/标定不可复现；循环播放卡在最后一帧。
"""

from __future__ import annotations

import numpy as np
import pytest

from _frames import draw_bobber, write_frame_dir
from fishbot.capture import FileSource


def test_file_source_sorted_and_loops(tmp_path):
    frames = []
    for i in range(3):
        f = np.zeros((20, 30, 3), np.uint8)
        f[:] = i * 10
        frames.append(f)
    write_frame_dir(tmp_path, frames)
    src = FileSource(tmp_path)
    assert src.size == (30, 20)
    got = [int(src.read()[0, 0, 0]) for _ in range(5)]
    assert got == [0, 10, 20, 0, 10]
    assert int(src.latest()[0, 0, 0]) == 10
    src.close()


def test_file_source_no_loop_holds_last_frame(tmp_path):
    frames = [np.full((8, 8, 3), v, np.uint8) for v in (1, 2)]
    write_frame_dir(tmp_path, frames)
    src = FileSource(tmp_path, loop=False)
    assert int(src.read()[0, 0, 0]) == 1
    assert int(src.read()[0, 0, 0]) == 2
    assert int(src.read()[0, 0, 0]) == 2
    src.close()


def test_file_source_missing_path_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        FileSource(tmp_path / "nope")
