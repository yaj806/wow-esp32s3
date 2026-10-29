# wow-esp32s3 · DGX 版 spec（分支 `dgx`）

本文件是唯一权威。施工中发现与本 spec 冲突或无法实现，写进进度文件并停在该项，不要自行改设计。

## 0. 目标与边界

在 DGX（Linux aarch64，Python 3.12）上运行的钓鱼接班程序：

```
Windows 游戏机 ──HDMI──▶ 采集卡 ──USB──▶ DGX
                                         │ 画面(+可选声音)
                                         ▼
                      规则判定（永远可用的兜底）
                      + 快速判定后端（类 Jev，可选）
                      + 大模型（最高层，可选，慢）
                                         │ 串口指令
                                         ▼
Windows ◀──USB(原生口, HID 键鼠)── ESP32-S3 ──UART 口──▶ DGX
```

Windows 上不运行任何本程序的组件。

**v1 不做**：移动/战斗/任务；光标接管检测；GUI；任何与聊天对象交互的功能（见 §7）。

## 1. 仓库布局

- 固件保持在仓库根：`platformio.ini`、`src/main.cpp`（PlatformIO 只编译 C/C++，`src/fish.py` 不受影响）。
- **不修改 `src/fish.py`**（朋友的 Windows 原版，保留参考）。
- 新增上位机：`host/`
  ```
  host/
    pyproject.toml          # 包名 fishbot，依赖：numpy, opencv-python-headless, pyserial；可选 extra audio: sounddevice
    config.example.toml
    README.md               # 中文，简洁：接线、配置、命令
    fishbot/
      __main__.py  cli.py  config.py
      capture.py   audio.py  hid.py
      rules.py     questions.py  decide.py  humanize.py
      dataset.py   bot.py   supervisor.py  log.py
      judge/
        __init__.py  base.py  systemone.py  openai_vlm.py  chain.py
    tests/
  ```
- `host/.venv/`、`runs/`、`dataset/` 加入 `.gitignore`。
- 根目录新增 `AGENTS.md`（项目说明，按 ~/agent-docs 约定，简洁）。

## 2. 固件（`src/main.cpp`，协议 v2）

### 2.1 platformio.ini
- `-DARDUINO_USB_MODE=0`（USB-OTG/TinyUSB，HID 必需，见 arduino-esp32 官方 USB 示例的模式检查）
- `-DARDUINO_USB_CDC_ON_BOOT=0`（`Serial` = UART0，走板上 "UART" 口接 DGX）
- 若官方 `espressif32` 平台自带的 arduino-esp32 核心没有 `USBHIDAbsoluteMouse`，改用 pioarduino 平台（arduino-esp32 3.x），并在 README 记录原因。

### 2.2 协议
每条命令一行，`\n` 结尾。**每条命令恰好回复一行**：成功 `ok <命令字>`，失败 `err <原因>`。动作完成后才回复。

| 命令 | 含义 |
|---|---|
| `p` | ping，回复 `ok p v2` |
| `c` | 下杆：按数字 `1`（保留朋友原语义） |
| `k,<键名>` | 按一下指定键。键名：单个可打印 ASCII 字符，或 `esc` `space` `enter` `tab` `f1`…`f12` |
| `r` | 鼠标右键单击 |
| `a,<x>,<y>` | 绝对坐标移动，x/y ∈ [0, 32767]（`USBHIDAbsoluteMouse`） |
| `g,<x>,<y>,<w>,<h>` | 相对移动模拟绝对定位（保留朋友的归零 + 比例补偿算法；归零后的等待由 1000ms 改为 100ms） |
| `m,<dx>,<dy>` | 相对移动（保留） |
| `s` | 释放全部键盘按键 **和** 鼠标按键 |

键按下保持时长、点击按下时长由命令可选参数给出：`c,<hold_ms>`、`k,<键名>,<hold_ms>`、`r,<hold_ms>`；缺省 80ms。上位机负责取值（见 §6）。

### 2.3 物理急停
BOOT 键（GPIO0）按一下切换 `halted` 状态。`halted` 时立即释放所有键鼠，之后除 `p` 外的所有命令回复 `err halted`、不执行。再按一下 BOOT 解除。`p` 在 halted 时回复 `ok p v2 halted`。

### 2.4 验收
`pio run -e esp32-s3-devkitc-1` 编译通过（PlatformIO 装在 `host/.venv` 或独立 venv，不装系统级）。贴出 RAM/Flash 占用。无法在本机实测 USB 枚举，README 写明待真机验证项。

## 3. 上位机：采集与输入

### 3.1 `capture.py`
`FrameSource` 协议：`read() -> np.ndarray`（BGR，uint8）、`size -> (w, h)`、`close()`。
- `UvcSource(device, width, height, fps)`：`cv2.VideoCapture(device, cv2.CAP_V4L2)`，优先 MJPG。
- `FileSource(path, loop=True)`：视频文件或图片目录（按文件名排序），离线开发与测试用。
- 后台线程持续读帧，`latest()` 取最新帧，避免缓冲区积压延迟。

### 3.2 `audio.py`（可选，缺 sounddevice 时整个模块可导入但 `available()==False`）
- `SplashDetector(threshold_db, cooldown_s)`：输入 float32 单声道块，算 RMS dB，过阈值触发，冷却期内不重复触发。纯函数部分不依赖 sounddevice，可单测。
- `MicSource(device, samplerate)`：sounddevice 输入流 → 喂 `SplashDetector`。

### 3.3 `hid.py`
- `Esp32Hid(port, baud=115200, ack_timeout_s=3)`：方法 `ping() cast(hold_ms) key(name, hold_ms) right_click(hold_ms) move_abs(x, y) move_homing(x, y, w, h) release_all()`。每个方法发命令并**等待对应 `ok`**；超时抛 `HidTimeout`；`err halted` 抛 `HidHalted`；其他 `err` 抛 `HidError`。
- `DryHid`：记录命令序列，立即返回 ok；测试与离线用。
- `frame_to_abs(x, y, frame_w, frame_h) -> (ax, ay)`：映射到 [0, 32767]，四舍五入并钳位。假设采集画面 = Windows 主显示器全屏。

## 4. 三层判定

原则：**模型做判断，代码做决定**。所有问题的措辞集中在 `questions.py`；决定逻辑是 `decide.py` 里的显式真值表。

### 4.1 规则层（`rules.py`，永远可用）
- `find_bobber(frame, roi, colors, tol, radius, min_area, max_area) -> Box | None`：两种颜色掩码 → 颜色 1 与膨胀后的颜色 2 求交 → 连通域 → 面积在 [min_area, max_area] 内取面积最大者 → 返回其外接框与**质心**（不是第一个像素，修正原版 `fish.py:203`）。
- `bite_changed(baseline, curr, pixel_thr, ratio_thr, p90_thr) -> bool`：沿用原版差分逻辑（高斯模糊、变化像素比例、P90）。
- `whisper_color_present(frame, chat_roi, color, tol, min_pixels) -> bool`：聊天框区域出现密语颜色像素。
- `frame_frozen(prev, curr, thr) -> bool`：画面几乎不变（掉线/卡死的规则信号，需持续 N 秒才算）。
- 所有阈值来自配置，不写死在函数里。

### 4.2 快速判定 + 大模型（`judge/`）
`judge/base.py` 定义类型化问题，接口形状对齐 TypeSafe System One：
- `Noul(id, instructions, criteria_true, criteria_false)` → `float`（P(yes)）
- `Choice(id, instructions, options: dict[name, description])` → `dict[name, prob]`
- `Box(id, instructions)` → `(x0, y0, x1, y1)`，图像宽高的分数
- `Judge.ask(image: np.ndarray | None, state: dict, questions: list) -> dict[id, answer]`，超时或任何失败抛 `JudgeError`。**失败绝不当作"否"。**
- 每个 Judge 声明能力：`supports_images`、`supports_box`。

后端：
1. `SystemOneJudge(base_url, model, api_key_env, supports_images, supports_box, timeout_s)`：`POST {base_url}/v1/systemone`。有图时把帧编码为 JPEG 放进 `assets`，`state` 里以引用串指代，并加请求头 `TypeSafe-Danger-Zone-Images: true`。API key 从环境变量名读取，不写进配置文件、不打印。兼容 TypeSafe Jev 云端（支持图像与 Box）以及本地 Kev/Laya 类服务（仅文本，`supports_images=false`）。
2. `OpenAIVisionJudge(base_url, model, api_key_env|None, timeout_s, extra_body)`：任意 OpenAI 兼容视觉模型（本机 `http://127.0.0.1:8890/v1` 的 `local-main`、Ollama、LM Studio、llama.cpp 等）。把一批问题合成一次请求，要求只输出 JSON：`{"<id>": <answer>}`，Noul 为 0–1 概率，Choice 为选项名到概率的映射，Box 为四个分数。去掉 Markdown 代码围栏后严格解析，结构不符即 `JudgeError`。`extra_body` 原样合入请求体（例如 `{"reasoning_effort": "none"}`）。
3. `JudgeChain(fast: Judge|None, smart: Judge|None)`：调用方说明需要的层级（`fast` / `smart` / `fast_then_smart`）。所需能力不满足的后端跳过。全部不可用或失败时返回 `None`，调用方回落规则层并记日志。

### 4.3 `questions.py`（全部措辞在此）
- `BOBBER_PRESENT`（Noul）：画面中是否有钓鱼浮标漂在水面上。
- `BOBBER_BOX`（Box）：浮标在哪里。与 `BOBBER_PRESENT` 同一请求发出，代码先看 Noul 再用 Box。
- `SCREEN_STATE`（Choice）：`fishing_normal` / `bags_full_message` / `in_combat` / `dialog_or_popup_open` / `disconnected_or_login_screen` / `loading_screen`，每个选项写成具体可见的情形。
- `WHISPER_VISIBLE`（Noul）：聊天框里是否有一条新的私聊消息。
- `CURSOR_ON_BOBBER`（Noul）：鼠标指针是否停在浮标上并显示为可互动形状（用于点击前确认，可选）。

### 4.4 `decide.py`（真值表，可单测）
阈值默认 yes ≥ 0.7、no ≤ 0.3，之间为"未定"。
- `supervise(rule_signals, judge_answers|None) -> Action`，Action ∈ `continue` / `stop(reason)`：
  - 规则：密语颜色出现 → stop("whisper")；画面冻结持续超过 `frozen_s` → stop("frozen")。
  - 判定：`disconnected_or_login_screen`、`in_combat`、`bags_full_message`、`dialog_or_popup_open` 任一 ≥ 0.7 → stop(对应原因)；`WHISPER_VISIBLE` ≥ 0.7 → stop("whisper")。
  - 未定区间 → continue 并记日志 `uncertain`。
  - judge 为 None（失败/未配置）→ 只看规则。
- `locate_choice(rule_box, judge_present, judge_box) -> (box, source) | None`：规则命中直接用规则；规则未命中且 judge Noul ≥ 0.7 → 用 judge 的框；否则 None。

## 5. 主流程（`bot.py`）与监督（`supervisor.py`）

状态机：`CAST → SETTLE → LOCATE → AIM → BASELINE → MONITOR → REEL → LOOT_WAIT → CAST`。
- `reel_mode = "click"`：LOCATE 必需；AIM 发绝对坐标（或 homing），**等 ESP32 的 ok 回复后**再等 `aim_settle_ms`，然后才拍基准帧（修正原版"鼠标还在动就拍基准"的问题）；REEL 右键。
- `reel_mode = "interact_key"`：跳过 LOCATE/AIM；咬钩判定必须用音频；REEL 按配置的互动键。配置校验：选此模式但音频不可用 → 启动即报错。
- MONITOR：`bite_source = "diff" | "audio" | "either"`；超过 `fishing_timeout_s` 未咬钩 → 重新下杆。
- LOCATE 连续失败 `max_locate_failures` 次 → stop("locate_failed")。
- 安全：`max_runtime_min`（默认 15）到点停；Ctrl-C、`HidHalted`、任何未处理异常 → 先 `release_all()` 再退出；退出码与原因写入日志。
- `supervisor.py`：独立线程，每 `interval_s`（默认 3s）取最新帧 → 规则信号 + （若配置）`JudgeChain.ask(smart 层, SCREEN_STATE + WHISPER_VISIBLE)` → `decide.supervise` → 需要停时设置停止标志。主循环在每个状态切换点检查该标志。judge 调用不得阻塞主循环。
- 停止时向终端打印醒目的停止原因（"有人私聊你，已停手" 等），供用户回来接手。

## 6. 拟人（`humanize.py`）

所有时序与轨迹参数来自配置的 `[humanize]` 段，可整体关闭（`enabled=false` 时用固定值，便于测试）。
- 反应延迟：咬钩到收杆、出鱼到再次下杆，按对数正态分布采样，配置中位数与离散度，并钳位到 [min, max]。
- 按键与点击按下时长：在配置区间内采样，随命令下发给固件。
- 鼠标轨迹：绝对模式下，从当前点到目标点生成带轻微弧度、先加速后减速的路径点序列（点数与总时长由距离决定），逐点 `a,x,y` 下发；落点在浮标框内按截断正态随机偏移，不总是正中心。
- 抛竿前偶尔的短停顿：按配置概率插入 [min, max] 秒的停顿。
- 提供纯函数以便测试：`sample_delay(rng, cfg)`、`path(rng, p0, p1, cfg) -> list[(x, y, dt)]`、`jitter_in_box(rng, box, cfg)`。随机源由调用方注入（`random.Random(seed)`），测试可复现。

## 7. 明确不做

- **不做任何代替用户与其他玩家或 GM 对话的功能**（包括用大模型自动回复私聊）。有人私聊 → 停手并提示用户，由用户本人处理。
- 不读写游戏内存，不注入游戏进程，Windows 上不运行任何组件。

## 8. 让规则不断迭代（`dataset.py`）

- 当规则层没找到浮标、而 judge 给出了 ≥ 0.7 的浮标框时，把该帧（PNG）与 judge 的框写入 `dataset/<日期>/`（JSONL 索引：时间、来源、框、Noul 概率）。同理记录规则与 judge 结论相反的监督帧。
- `python -m fishbot recalibrate --dataset dataset/ --config cfg.toml`：对已收集样本中框内像素做颜色聚类，输出建议的 `colors`/`tol` 配置片段，并报告新参数在这些样本上的规则命中率（旧参数 vs 新参数）。不自动改写配置文件。
- 该数据集日后可直接用于训练小型检测模型（v1 不做训练）。

## 9. 命令行（`cli.py`）

- `run --config cfg.toml [--capture file:<path>|uvc:<dev>] [--hid dry|serial:<port>] [--max-cycles N]`
- `snap --config cfg.toml --out frame.png`：存一帧，用于标定。
- `calibrate-colors --image x.png --box x0,y0,x1,y1`：输出框内两种主色与建议容差。
- `probe-judge --config cfg.toml --image x.png [--tier fast|smart]`：对一张图问 §4.3 全部问题，打印答案与耗时。用来快速试任何本地模型。
- `recalibrate`：见 §8。

## 10. 日志（`log.py`）

每次运行写 `runs/<时间戳>.jsonl`：每次状态切换、定位结果与来源（rule/judge）、咬钩触发来源、发出的 HID 命令、judge 请求耗时与答案（不含图片与密钥）、停止原因。默认不再每次存截图（原版 `fish.py:153` 会无限增长）；`save_frames=true` 时才存，且有上限 `max_saved_frames`。

## 11. 测试（`host/tests/`，pytest）

测试要写清"为什么"：每个测试的 docstring 说明它防的是哪种真实故障。至少覆盖：
1. `find_bobber`：合成水面噪声背景 + 双色浮标块 → 质心误差 ≤ 5px；只有零散小色点 → None；无浮标 → None。
2. `bite_changed`：静止加噪声不触发；浮标轻微起伏不触发；水花大变化在 2 帧内触发。
3. `SplashDetector`：底噪不触发；爆发触发；冷却期内不重复触发。
4. `hid`：用假串口验证每条命令的**确切字节**（特别是 `g` 必须是 5 个字段，防原版 `fish.py:336` 的字段不符问题）；ack 超时抛 `HidTimeout`；`err halted` 抛 `HidHalted`；`frame_to_abs` 边界与钳位。
5. `SystemOneJudge`：本地假 HTTP 服务校验请求体结构（assets、引用串、questions）与图像请求头；解析答案；HTTP 500、超时、畸形 JSON → `JudgeError`。
6. `OpenAIVisionJudge`：假服务返回带代码围栏的 JSON 能解析；缺字段或类型错 → `JudgeError`；`extra_body` 被合入。
7. `JudgeChain`：能力不满足时跳过；全部失败返回 None。
8. `decide`：真值表每一行，包括未定区间与 judge 为 None。
9. `humanize`：固定种子下可复现；延迟落在 [min, max]；路径首尾点正确、单调接近目标；抖动落在框内。
10. `bot`：`FileSource` + `DryHid` + 假 judge 跑完 N 个循环，命令序列符合预期；规则未命中且 judge 命中 → 使用 judge 框并写入 dataset；监督器报 whisper → 以 "whisper" 停止且发出 `s`；`max_runtime_min` 生效（注入假时钟）；`interact_key` 模式无音频 → 配置错误。
11. `recalibrate`：在合成样本上新参数命中率 ≥ 旧参数。

## 12. 验收标准

1. `cd host && .venv/bin/python -m pytest -q`：全部通过，0 skipped（如有 skip 必须逐条列出原因）。
2. `pio run` 固件编译通过，贴出输出尾部。
3. 离线冒烟：用测试生成的合成帧目录跑 `run --capture file:... --hid dry --max-cycles 3`，退出码 0，贴出 JSONL 前 20 行。
4. `probe-judge` 对一张合成图打本机 `local-main`（`http://127.0.0.1:8890/v1`，`extra_body={"reasoning_effort":"none"}`）成功，贴出答案与耗时。**不得调用 TypeSafe 云端**（未获授权，只用假服务测试）。
5. `src/fish.py` 未改动；main 分支未改动；未推送任何东西。

## 13. v1.1 增量（2026-10-29 用户决定，优先于前文冲突处）

### 13.1 不用 Jev 云端
Jev 收费，不接入。`SystemOneJudge` 保留，只作为本地 Kev / Laya 类服务的接口（仅文本），配置默认关闭。

### 13.2 视觉替代声音
- 默认 `bite_source = "diff"`，`[audio] enabled = false`。声音降为可选的第二票。
- `reel_mode = "interact_key"` 不再强制要求声音：`bite_source = "diff"` 时照常 LOCATE（只用来确定监控区域），**跳过 AIM**，REEL 按互动键。这样整个流程不移动鼠标。
- 配置校验改为：`interact_key` + `audio`/`either` 但音频不可用 → 报错；`interact_key` + `diff` 合法。§5 与 §11 第 10 条中「interact_key 无音频即报错」作废，测试改为覆盖新规则。

### 13.3 本地快速看图层：`judge/yoloe.py`
- `YoloeJudge(weights, prompt_image, prompt_boxes, conf, device)`：基于 Ultralytics YOLOE 的**视觉提示**模式（给一张参考截图和浮标框，不训练）。支持 `BOBBER_PRESENT`（取最高检测置信度）与 `BOBBER_BOX`；`supports_images=True`、`supports_box=True`；不支持 Choice（`SCREEN_STATE` 由 JudgeChain 跳过、交给 smart 层）。
- 作为 `fast` 层接入 `JudgeChain`。检测置信度不是校准概率，`present` 阈值单独配置（`[judge.yoloe] present_threshold`），不复用 0.7。
- `ultralytics` 是可选依赖（extra `vision`），主包导入不依赖它。单测用注入的假预测器，不需要装 ultralytics。
- 新增 CLI：`probe-yoloe --config cfg.toml --image x.png`，打印检测框、置信度、耗时与所用设备。

### 13.4 本机采集与热键（给不用 DGX 的部署）
- `MssSource(monitor=1)`：本机截屏（可选依赖 `mss`），仅用于游戏机和程序在同一台电脑的部署。
- `[safety] stop_hotkey`（如 `"f8"`）：可选依赖 `pynput`，按下即停；默认关闭，DGX 部署不需要。

### 13.5 三套配置预设（取代 `config.example.toml`）
- `host/config.dgx-windows.toml`：采集卡 + ESP32 串口 + local-main；带鱼屏的说明（`Win+P` 切到「仅第二屏幕」）。
- `host/config.dgx-mac.toml`：同上，游戏机为 Mac；注释写明：首次插入 ESP32 会弹出「键盘设置助理」，需要手动点完；绝对坐标鼠标需实测，不行就切换为 `relative_homing`。
- `host/config.friend-windows.toml`：`MssSource` + ESP32（`COM6`）+ 可选本地模型（Ollama 默认地址 `http://127.0.0.1:11434/v1`，默认关闭）+ `stop_hotkey="f8"`。

### 13.6 给朋友的使用说明
`docs/friend/README.md`（中文，面向 Windows 单机、没有 DGX 的用户）：接线（同一台 Windows 电脑：ESP32 原生 USB 口当键鼠，UART 口是 COM 口）、用 PlatformIO 刷固件、装 Python 包（`pip install -e host[windows]`）、标定颜色、运行、可选接本地模型。只写步骤和命令，不写本方案的背景。

### 13.7 v1.1 验收（在 §12 基础上追加）
1. 全部单测通过、0 skipped。
2. `probe-yoloe` 在 DGX 上跑通：用合成图做视觉提示，在另一张合成图上检出浮标，贴出检测框、置信度、耗时与设备（cuda 或 cpu 都接受，如实写明）。ultralytics 装进 `host/.venv`。
3. 三套预设都能通过配置加载与校验（单测覆盖）。
