# fishbot（DGX 上位机）

Windows 上不运行任何组件：画面经采集卡进 DGX，DGX 判定后经 ESP32-S3 以 USB 键鼠操作游戏。

```
游戏机 ─HDMI→ 采集卡 ─USB→ DGX ──UART──→ ESP32-S3 ─USB(原生口)→ 游戏机
                              └ 规则 + 快速判定 + 大模型（可选）
```

## 接线

| 连接 | 说明 |
|---|---|
| ESP32-S3 原生 USB 口 | 接 Windows，枚举为键鼠（`ARDUINO_USB_MODE=0`） |
| ESP32-S3 UART 口 | TX/RX/GND 接 DGX 的 USB 串口（`Serial` = UART0） |
| BOOT 键（GPIO0） | 按一下切物理急停：立即松开全部键鼠，除 `p` 外拒绝命令 |
| 采集卡 | HDMI 接游戏机，USB 接 DGX（优先 MJPG，`/dev/video*`） |

## 安装

```bash
cd host
python3 -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/pip install platformio        # 编译固件用，不装系统级
.venv/bin/python -m pytest -q           # 全部测试
cd .. && host/.venv/bin/pio run -e esp32-s3-devkitc-1
```

音频是可选项：`pip install -e '.[audio]'`（需要系统 PortAudio）。缺它时 `audio.py` 仍可导入，
`interact_key` 模式与 `bite_source=audio/either` 会在启动时报配置错误。

## 配置与标定

```bash
cp host/config.example.toml host/cfg.toml
.venv/bin/python -m fishbot snap --config cfg.toml --out frame.png          # 存一帧
.venv/bin/python -m fishbot calibrate-colors --image frame.png --box 800,400,1000,600
# 把输出的 colors / tolerance 填进 cfg.toml [rules]
```

`probe-judge` 用来快速试任意本地模型：把后端写进 `[judge.fast]` 或 `[judge.smart]`
（`type = "systemone"` 或 `"openai"`），然后：

```bash
.venv/bin/python -m fishbot probe-judge --config cfg.toml --image frame.png --tier smart
```

API key 只从环境变量名读取（`api_key_env`），不写进配置文件、不打印。
配置里的 judge 段默认注释掉——没有模型时只跑规则层。

## 命令

```bash
.venv/bin/python -m fishbot run --config cfg.toml \
    --capture uvc:/dev/video0 --hid serial:/dev/ttyUSB0 [--max-cycles N]
.venv/bin/python -m fishbot run --config cfg.toml \
    --capture file:samples/ --hid dry --max-cycles 3        # 离线冒烟
.venv/bin/python -m fishbot recalibrate --dataset dataset/ --config cfg.toml
```

`run` 的停止原因会醒目打印（如「有人私聊你，已停手」），每次运行写
`runs/<时间戳>.jsonl`。默认不存截图；`[log] save_frames = true` 时按 `max_saved_frames` 上限保存。

## 固件协议 v2

每条命令一行（`\n`），每条命令恰好回一行：`ok <命令字>` 或 `err <原因>`，动作完成后才回。

| 命令 | 含义 |
|---|---|
| `p` | ping：`ok p v2`；急停中 `ok p v2 halted` |
| `c[,hold_ms]` | 下杆，按数字 `1`（默认 80ms） |
| `k,<键名>[,hold_ms]` | 按键；键名为单个可打印 ASCII 或 `esc space enter tab f1..f12` |
| `r[,hold_ms]` | 鼠标右键单击 |
| `a,x,y` | 绝对坐标移动，x/y ∈ [0, 32767] |
| `g,x,y,w,h` | 归零 + 比例补偿的相对模拟绝对定位（归零后等 100ms） |
| `m,dx,dy` | 相对移动 |
| `s` | 释放全部键盘与鼠标按键 |

急停中除 `p` 外一律 `err halted`，不执行。

## 待真机验证

本机只能编译，没有接板子/采集卡，以下项需上机确认：

1. USB 枚举为键鼠（`ARDUINO_USB_MODE=0`），且 `Serial` 走 UART 口而不是 USB CDC。
2. `USBHIDAbsoluteMouse` 的 `a,x,y` 坐标与实际屏幕四角对齐（不同缩放/多屏需重测）。
3. 绝对移动用 `USBHIDAbsoluteMouse`、点击用相对 `USBHIDMouse`（两个 HID 设备共享系统光标）时，右键落点正确。
4. `g` 的 0.925/0.865 补偿参数与 100ms 归零等待在目标机器上是否够。
5. 采集卡在 MJPG 下能达到配置的分辨率/帧率；UVC 后台线程不积压。
6. BOOT 键 30ms 去抖与「按下切换」手感。
7. 浏览器/游戏窗口的私聊颜色与聊天框区域需按实际画面标定 `whisper_color` / `chat_roi`。

PlatformIO 平台为官方 `espressif32`（8.0.0，arduino-esp32 3.3.12），
自带 `USBHIDAbsoluteMouse`，无需换 pioarduino；其 USB 库缺 `FS` 依赖声明，
`platformio.ini` 里用 `-I$PROJECT_PACKAGES_DIR/.../FS/src` 补了头文件路径。
