# fishbot（DGX 上位机）

Windows / Mac 游戏机上不运行任何组件：画面经采集卡进 DGX（或本机截屏），
DGX 判定后经 ESP32-S3 以 USB 键鼠操作游戏。

```
游戏机 ─HDMI→ 采集卡 ─USB→ DGX ──UART──→ ESP32-S3 ─USB(原生口)→ 游戏机
                              └ 规则 + 快速判定 + 大模型（可选）
```

## 接线

| 连接 | 说明 |
|---|---|
| ESP32-S3 原生 USB 口 | 接游戏机，枚举为键鼠（`ARDUINO_USB_MODE=0`） |
| ESP32-S3 UART 口 | TX/RX/GND 接 DGX 的 USB 串口（`Serial` = UART0）；朋友的 Windows 单机版接 COM 口 |
| BOOT 键（GPIO0） | 按一下切物理急停：立即松开全部键鼠，除 `p` 外拒绝命令 |
| 采集卡 | HDMI 接游戏机，USB 接 DGX（优先 MJPG，`/dev/video*`） |

## 安装

```bash
cd host
python3 -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/pip install platformio           # 编译固件用，不装系统级
.venv/bin/python -m pytest -q              # 全部测试
cd .. && host/.venv/bin/pio run -e esp32-s3-devkitc-1
```

可选 extra：

- `pip install -e '.[vision]'`：YOLOE 快速判定（ultralytics）。
- `pip install -e '.[audio]'`：声音水花检测（sounddevice + 系统 PortAudio）。
- `pip install -e '.[windows]'`：本机截屏与热键（mss、pynput），朋友单机版用。

缺音频库时 `audio.py` 仍可导入；`bite_source=audio/either` 会在启动时报配置错误。

## 配置预设

| 文件 | 场景 |
|---|---|
| `config.dgx-windows.toml` | DGX + Windows 游戏机：采集卡 + ESP32 串口 + 本机 `local-main`；带鱼屏按 `Win+P` 选「仅第二屏幕」 |
| `config.dgx-mac.toml` | 同上，游戏机为 Mac；首次插 ESP32 要手动点完「键盘设置助理」，绝对坐标不准则改 `aim_mode = "homing"` |
| `config.friend-windows.toml` | 朋友的单机 Windows：`MssSource` 截屏 + `COM6` + 可选 Ollama，`F8` 热键停 |

```bash
cp host/config.dgx-windows.toml host/cfg.toml
```

标定（颜色与聊天框区域按实际画面改）：

```bash
.venv/bin/python -m fishbot snap --config cfg.toml --out frame.png
.venv/bin/python -m fishbot calibrate-colors --image frame.png --box 800,400,1000,600
# 把输出的 colors / tolerance 填进 cfg.toml [rules]
```

`probe-judge` 试任意 OpenAI 兼容 / System One 形状后端（写进 `[judge.fast]` 或 `[judge.smart]`）：

```bash
.venv/bin/python -m fishbot probe-judge --config cfg.toml --image frame.png --tier smart
```

`probe-yoloe` 试视觉提示检测（`[judge.yoloe]` 里配参考图与框）：

```bash
.venv/bin/python -m fishbot probe-yoloe --config cfg.toml --image frame.png
```

API key 只从环境变量名读取（`api_key_env`），不写进配置文件、不打印。
预设里的 judge 段默认关闭（`config.dgx-*.toml` 的 smart 层除外）——没有模型时只跑规则层。

## YOLOE 实测（DGX GB10）

模型 `yoloe-11s-seg.pt`，视觉提示模式，合成图实测：

| 设备 | 耗时 |
|---|---|
| DGX GB10，`cuda:0`，预热后 10 次 | 中位 **89 ms**，P90 **150 ms**；检测框与目标吻合 |
| 同机 CPU | 中位 **621 ms** |
| CPU 首次推理（含模型加载） | 约 **3 s** |

`config.dgx-windows.toml` / `config.dgx-mac.toml` 的 `[judge.yoloe]` 示例因此用
`device = "cuda:0"`；没有 CUDA 的机器改成 `device = "cpu"`（朋友的单机预设即 CPU）。

## 命令

```bash
.venv/bin/python -m fishbot run --config cfg.toml \
    --capture uvc:/dev/video0 --hid serial:/dev/ttyUSB0 [--max-cycles N]
.venv/bin/python -m fishbot run --config cfg.toml \
    --capture file:samples/ --hid dry --max-cycles 3        # 离线冒烟
.venv/bin/python -m fishbot recalibrate --dataset dataset/ --config cfg.toml
```

采集源：`uvc:<dev>`、`mss:<显示器号>`、`file:<目录或视频>`。
`run` 的停止原因会醒目打印（如「有人私聊你，已停手」），每次运行写
`runs/<时间戳>.jsonl`。默认不存截图；`[log] save_frames = true` 时按 `max_saved_frames` 上限保存。

`reel_mode = "interact_key"` 时：`bite_source = "diff"`（默认）照常 LOCATE 只为确定监控区域，
**不移动鼠标**，收杆按互动键；只有 `audio/either` 才要求音频。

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
7. Mac 上首次插入的键盘设置助理、以及绝对坐标是否可用（不可用改 `homing`）。
8. 浏览器/游戏窗口的私聊颜色与聊天框区域需按实际画面标定 `whisper_color` / `chat_roi`。
9. YOLOE 视觉提示在真实画面上是否足够稳（合成图已能检出，真实场景需实测置信度与阈值）。

PlatformIO 平台为官方 `espressif32`（8.0.0，arduino-esp32 3.3.12），
自带 `USBHIDAbsoluteMouse`，无需换 pioarduino；其 USB 库缺 `FS` 依赖声明，
`platformio.ini` 里用 `-I$PROJECT_PACKAGES_DIR/.../FS/src` 补了头文件路径。
