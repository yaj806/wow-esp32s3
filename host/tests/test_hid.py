"""HID 协议测试：每条命令的确切字节、ack 超时、err halted、坐标映射。

防的故障：
- `g` 少写字段（原版 fish.py:336 的 `g,{x},{y}` 与固件 4 参数不符）；
- 固件没回复就继续，导致鼠标悬在半路拍基准帧；
- 物理急停后上位机还在发按键。
"""

from __future__ import annotations

import pytest

from fishbot.hid import (
    DryHid,
    Esp32Hid,
    HidError,
    HidHalted,
    HidTimeout,
    frame_to_abs,
)


class FakeSerial:
    def __init__(self, replies=None):
        self.writes: list[bytes] = []
        self.replies = list(replies or [])

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        return len(data)

    def flush(self) -> None:
        pass

    def readline(self) -> bytes:
        if self.replies:
            return self.replies.pop(0)
        return b""


def make_hid(replies=None, timeout=0.05) -> tuple[Esp32Hid, FakeSerial]:
    fake = FakeSerial(replies)
    hid = Esp32Hid("/dev/fake", ack_timeout_s=timeout, serial_factory=lambda port, baud: fake)
    return hid, fake


def test_ping_bytes_and_reply():
    hid, fake = make_hid([b"ok p v2\n"])
    assert hid.ping() == "ok p v2"
    assert fake.writes == [b"p\n"]


def test_cast_bytes_with_and_without_hold():
    hid, fake = make_hid([b"ok c\n", b"ok c\n"])
    hid.cast()
    hid.cast(120)
    assert fake.writes == [b"c\n", b"c,120\n"]


def test_key_bytes():
    hid, fake = make_hid([b"ok k\n", b"ok k\n"])
    hid.key("esc")
    hid.key("a", 90)
    assert fake.writes == [b"k,esc\n", b"k,a,90\n"]


def test_right_click_bytes():
    hid, fake = make_hid([b"ok r\n", b"ok r\n"])
    hid.right_click()
    hid.right_click(110)
    assert fake.writes == [b"r\n", b"r,110\n"]


def test_move_abs_bytes():
    hid, fake = make_hid([b"ok a\n"])
    hid.move_abs(1234, 5678)
    assert fake.writes == [b"a,1234,5678\n"]


def test_move_homing_has_exactly_five_fields():
    hid, fake = make_hid([b"ok g\n"])
    hid.move_homing(10, 20, 1920, 1080)
    assert fake.writes == [b"g,10,20,1920,1080\n"]
    assert len(fake.writes[0].decode().strip().split(",")) == 5


def test_release_all_bytes():
    hid, fake = make_hid([b"ok s\n"])
    hid.release_all()
    assert fake.writes == [b"s\n"]


def test_timeout_raises():
    hid, _ = make_hid([])
    with pytest.raises(HidTimeout):
        hid.ping()


def test_halted_raises_dedicated_exception():
    hid, _ = make_hid([b"err halted\n"])
    with pytest.raises(HidHalted):
        hid.cast()


def test_other_error_raises_hid_error():
    hid, _ = make_hid([b"err bad key\n"])
    with pytest.raises(HidError):
        hid.key("zzz")


def test_frame_to_abs_boundaries_and_clamp():
    assert frame_to_abs(0, 0, 1920, 1080) == (0, 0)
    assert frame_to_abs(1919, 1079, 1920, 1080) == (32767, 32767)
    assert frame_to_abs(-10, 5000, 1920, 1080) == (0, 32767)


def test_dry_hid_records_commands():
    hid = DryHid()
    hid.ping()
    hid.cast(80)
    hid.move_homing(1, 2, 3, 4)
    assert hid.commands == ["p", "c,80", "g,1,2,3,4"]
