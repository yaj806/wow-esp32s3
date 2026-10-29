# Windows 单机使用说明

游戏和程序在同一台 Windows 电脑上：程序用本机截屏找浮标，通过 ESP32 发键鼠操作。
不需要 DGX、不需要采集卡。有本地模型可选，没有也能跑（规则层永远可用）。

想让游戏机上不跑任何本程序的东西（采集卡 + 另一台机器），硬件怎么选、线怎么接，见 [`../hardware.md`](../hardware.md)。

## 1. 准备

- Windows 10/11，Python 3.11 或更新（安装时勾选 “Add Python to PATH”）。
- ESP32-S3 开发板（带原生 USB 口）。
- 一根数据线接 ESP32 原生 USB 口，一根 USB-TTL 串口线接 UART 口（或板子自带的 UART 转 USB）。

## 2. 接线

| 接口 | 接到 |
|---|---|
| ESP32 原生 USB 口 | 电脑（会枚举成键盘/鼠标） |
| ESP32 UART 口 TX/RX/GND | USB-TTL 串口线（电脑上是一个 COM 口） |
| BOOT 键 | 不用接；按一下就是物理急停 |

串口号在「设备管理器 → 端口 (COM 和 LPT)」里看，后面把 `COM6` 换成你的。

## 3. 刷固件

在本仓库根目录（有 `platformio.ini` 的那层）：

```bat
pip install platformio
pio run -t upload --upload-port COM6
```

看到 `SUCCESS` 即可。若提示找不到串口，先装 CH340/CP210x 驱动（按板子上的芯片）。

## 4. 安装上位机

```bat
cd host
python -m venv .venv
.venv\Scripts\pip install -e ".[windows]"
```

## 5. 配置

```bat
copy config.friend-windows.toml cfg.toml
```

打开 `cfg.toml`，至少改两处：

- `[hid] transport = "serial:COM6"`：换成你的 COM 口。
- `[capture] source = "mss:1"`：`1` 是主显示器；多屏可改 2、3。

其余参数可以先用默认值。

## 6. 标定颜色

先存一帧带浮标的画面：

```bat
.venv\Scripts\python -m fishbot snap --config cfg.toml --out frame.png
```

用画图/截图工具量出浮标所在方框（像素 `x0,y0,x1,y1`），然后：

```bat
.venv\Scripts\python -m fishbot calibrate-colors --image frame.png --box 800,400,1000,600
```

把输出的 `colors` 和 `tolerance` 填进 `cfg.toml` 的 `[rules]`。

私聊提示颜色也建议标定：把 `whisper_color` 改成聊天框里私聊文字的颜色，
`chat_roi` 设成聊天框区域，避免把别的频道当成私聊。

## 7. 试跑

先跑 3 个循环，确认鼠标落点、收杆和重新抛竿都正常：

```bat
.venv\Scripts\python -m fishbot run --config cfg.toml --hid serial:COM6 --max-cycles 3
```

正常后去掉 `--max-cycles` 长时间跑。日志在 `runs\`。

停下：按 `F8`（`[safety] stop_hotkey`），或按板子上的 BOOT 键（物理急停，最可靠）。
停止时终端会打印原因，例如「有人私聊你，已停手」。

## 8. 可选：本机模型

装了 [Ollama](https://ollama.com) 并拉了视觉模型（如 `ollama pull qwen2.5vl`）后，
把 `cfg.toml` 里 `[judge.smart]` 的注释去掉：

```toml
[judge.smart]
type = "openai"
base_url = "http://127.0.0.1:11434/v1"
model = "qwen2.5vl"
timeout_s = 60
```

没有模型也能跑，只是判断全靠规则与差分。

## 9. 常见问题

- **电脑没反应/不认键鼠**：确认线插在 ESP32 的「USB」原生口而不是 UART 口；重新插拔；
  换一根能传数据的线。
- **鼠标点偏**：先确认游戏是窗口全屏或无边框窗口，且分辨率与 `[capture]` 一致；
  仍偏就改 `[bot] aim_mode = "homing"` 重新试。
- **总是找不到浮标**：重新标定颜色；检查画面里是否有多余的同色物体；
  也可把 `roi` 限制在水面区域。
- **误收杆**：把 `ratio_thr` 调大或 `consecutive` 调到 3；确认基准帧拍摄时鼠标已停稳。
