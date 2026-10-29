"""ESP32-S3 串口 HID 客户端（协议 v2）。

每条命令发一行，动作完成后才回复一行：`ok <命令字>` 或 `err <原因>`。
上位机每个动作都等对应 ack，绝不"发完就当下一步"。
"""

from __future__ import annotations

import time
from typing import Callable, Sequence

import serial


class HidError(RuntimeError):
    """固件明确返回了 err。"""


class HidHalted(HidError):
    """固件处于物理急停状态（BOOT 键被按下）。"""


class HidTimeout(HidError):
    """固件在超时内没有回复。"""


def frame_to_abs(x: float, y: float, frame_w: int, frame_h: int) -> tuple[int, int]:
    """采集画面坐标 → 绝对 HID 坐标 [0, 32767]（假设画面 = 主显示器全屏）。"""
    fw = max(2, int(frame_w))
    fh = max(2, int(frame_h))
    ax = round(float(x) * 32767.0 / (fw - 1))
    ay = round(float(y) * 32767.0 / (fh - 1))
    ax = min(32767, max(0, int(ax)))
    ay = min(32767, max(0, int(ay)))
    return ax, ay


class Esp32Hid:
    """串口客户端。构造时打开端口；close() 关闭。"""

    def __init__(
        self,
        port: str,
        baud: int = 115200,
        ack_timeout_s: float = 3.0,
        serial_factory: Callable[[str, int], object] | None = None,
    ) -> None:
        self.port = port
        self.baud = int(baud)
        self.ack_timeout_s = float(ack_timeout_s)
        factory = serial_factory or (lambda p, b: serial.Serial(p, b, timeout=0.05))
        self._ser = factory(port, self.baud)
        self.commands: list[str] = []

    # ---- 底层 ----
    def _expect(self, line: str, token: str) -> str:
        self.commands.append(line)
        self._ser.write((line + "\n").encode("utf-8"))
        self._ser.flush()
        deadline = time.monotonic() + self.ack_timeout_s
        while time.monotonic() < deadline:
            raw = self._ser.readline()
            if not raw:
                continue
            reply = raw.decode("utf-8", errors="replace").strip()
            if not reply:
                continue
            if reply.startswith("err"):
                if reply == "err halted" or "halted" in reply:
                    raise HidHalted("固件处于物理急停状态")
                raise HidError(reply)
            parts = reply.split()
            if parts and parts[0] == "ok":
                # 固件对 p 的回复是 `ok p v2`，其余是 `ok <命令字>`。
                if len(parts) >= 2 and parts[1] == token:
                    return reply
                continue
        raise HidTimeout(f"等待 {line!r} 的 ack 超时（{self.ack_timeout_s}s）")

    # ---- 命令 ----
    def ping(self) -> str:
        return self._expect("p", "p")

    def cast(self, hold_ms: int | None = None) -> str:
        line = "c" if hold_ms is None else f"c,{int(hold_ms)}"
        return self._expect(line, "c")

    def key(self, name: str, hold_ms: int | None = None) -> str:
        line = f"k,{name}" if hold_ms is None else f"k,{name},{int(hold_ms)}"
        return self._expect(line, "k")

    def right_click(self, hold_ms: int | None = None) -> str:
        line = "r" if hold_ms is None else f"r,{int(hold_ms)}"
        return self._expect(line, "r")

    def move_abs(self, x: int, y: int) -> str:
        return self._expect(f"a,{int(x)},{int(y)}", "a")

    def move_homing(self, x: int, y: int, w: int, h: int) -> str:
        return self._expect(f"g,{int(x)},{int(y)},{int(w)},{int(h)}", "g")

    def move_rel(self, dx: int, dy: int) -> str:
        return self._expect(f"m,{int(dx)},{int(dy)}", "m")

    def release_all(self) -> str:
        return self._expect("s", "s")

    def close(self) -> None:
        try:
            self._ser.close()
        except Exception:  # noqa: BLE001
            pass


class DryHid:
    """离线/测试用：记录命令序列，立即返回 ok。"""

    port = "dry"

    def __init__(self) -> None:
        self.commands: list[str] = []

    def _record(self, line: str) -> str:
        self.commands.append(line)
        return f"ok {line.split(',')[0]}"

    def ping(self) -> str:
        return self._record("p")

    def cast(self, hold_ms: int | None = None) -> str:
        return self._record("c" if hold_ms is None else f"c,{int(hold_ms)}")

    def key(self, name: str, hold_ms: int | None = None) -> str:
        return self._record(f"k,{name}" if hold_ms is None else f"k,{name},{int(hold_ms)}")

    def right_click(self, hold_ms: int | None = None) -> str:
        return self._record("r" if hold_ms is None else f"r,{int(hold_ms)}")

    def move_abs(self, x: int, y: int) -> str:
        return self._record(f"a,{int(x)},{int(y)}")

    def move_homing(self, x: int, y: int, w: int, h: int) -> str:
        return self._record(f"g,{int(x)},{int(y)},{int(w)},{int(h)}")

    def move_rel(self, dx: int, dy: int) -> str:
        return self._record(f"m,{int(dx)},{int(dy)}")

    def release_all(self) -> str:
        return self._record("s")

    def close(self) -> None:
        pass
