# wow-esp32s3 — Agent 指南

魔兽世界钓鱼接班：画面经采集卡进 DGX，DGX 做三层判定（规则永远可用 + 快速判定 + 大模型），
经 UART 让 ESP32-S3 以 USB 键鼠操作 Windows 游戏机。**Windows 上不运行任何组件。**

- 唯一权威设计：`docs/spec-dgx.md`；施工记录：`/tmp/wow-dgx-progress.md`
- 上位机说明：`host/README.md`；配置预设：`host/config.dgx-windows.toml` / `host/config.dgx-mac.toml` / `host/config.friend-windows.toml`
- 朋友单机版说明：`docs/friend/README.md`
- `src/fish.py` 是朋友的 Windows 原版，**只读**，不要修改
- 固件协议 v2：`src/main.cpp`（每命令恰好一行 `ok`/`err` 回复，BOOT 键物理急停）

## 运行事实
| 项 | 值 |
|---|---|
| 分支 | `dgx`（DGX 版），`main` 是朋友的原始仓库 |
| 上位机 | Python 3.12，`host/`，包名 `fishbot`，venv 在 `host/.venv` |
| 测试 | `cd host && .venv/bin/python -m pytest -q`（2026-10-29：111 passed, 0 skipped） |
| 固件 | `host/.venv/bin/pio run -e esp32-s3-devkitc-1`（PlatformIO 装在 venv，不装系统级） |
| 运行时产物 | `runs/`（JSONL 日志）、`dataset/`（规则漏检/分歧帧），均已 gitignore |
| 依赖 | numpy、opencv-python-headless、pyserial；可选 extra：`vision`(ultralytics) / `audio`(sounddevice) / `windows`(mss, pynput) |

## 红线
1. 不修改 `src/fish.py`；不推送、不改 `main`、不 rebase/改写历史（除用户明确要求）。
2. 不调用 TypeSafe 云端，不读取 `TYPESAFE_API_KEY`；判定后端测试只用本地假 HTTP 服务。
3. 没有系统音频库时保持音频可选：`audio.py` 必须可导入，测试不得依赖 PortAudio。
4. 模型只回答问题，决定逻辑必须在 `fishbot/decide.py` 显式真值表里；judge 失败绝不当作「否」。
5. 安全路径不能省：退出/异常先 `release_all()`；每个状态切换点检查停止标志。
6. 不替用户与其他玩家/GM 对话；有人私聊只停手并提示。
7. `uvc`/`serial` 设备路径与标定参数因机器而异，写进 `cfg.toml`（不入库）。

## 代码地图
| 文件 | 作用 |
|---|---|
| `fishbot/rules.py` | 双色浮标定位（真质心）、咬钩差分、密语颜色、冻结检测 |
| `fishbot/questions.py` | 所有问模型的措辞（Noul / Choice / Box） |
| `fishbot/judge/` | `base` 类型与严格校验 · `systemone`（TypeSafe 形状）· `openai_vlm`（任意 OpenAI 兼容）· `chain` |
| `fishbot/decide.py` | 真值表：规则信号 + judge 概率 → 继续/停手；定位框来源选择 |
| `fishbot/bot.py` | CAST→SETTLE→LOCATE→AIM→BASELINE→MONITOR→REEL→LOOT_WAIT 状态机 |
| `fishbot/supervisor.py` | 独立监督线程（规则 + smart judge），只设停止标志，不卡主循环 |
| `fishbot/humanize.py` | 反应延迟、按键时长、鼠标轨迹、框内抖动（随机源注入） |
| `fishbot/dataset.py` | 漏检帧入库与 `recalibrate` 颜色聚类（不改配置） |
| `fishbot/judge/yoloe.py` | YOLOE 视觉提示后端（只答浮标问题，present 阈值独立） |
| `fishbot/capture.py` · `hid.py` · `log.py` · `cli.py` | 采集源（uvc/mss/file）· 串口协议 · JSONL 日志 · 命令行 |
| `fishbot/safety.py` | 可选本机热键急停（pynput） |
| `src/main.cpp` | 固件协议 v2、绝对鼠标、物理急停 |

## 已知坑 / 待真机验证
- 只在本机编译过固件，未上板：USB 枚举、绝对坐标对齐、双 HID 鼠标点击、`g` 补偿参数、
  BOOT 去抖、采集卡 MJPG 帧率都待实测（清单见 `host/README.md`）。
- arduino-esp32 3.x 的 USB 库缺 `FS` 依赖声明，`platformio.ini` 用 `-I$PROJECT_PACKAGES_DIR/.../FS/src` 绕过。
- 官方 `espressif32` 平台已自带 `USBHIDAbsoluteMouse`，不需要 pioarduino。
- YOLOE 检测置信度不是校准概率：用 `[judge.yoloe] present_threshold`，不要套 0.7；
  `Answers.present_threshold` 由判定链带回给 bot。
- `reel_mode=interact_key` + `bite_source=diff` 不要求音频，且跳过 AIM（不移动鼠标）。
- 监督线程与主循环共享采集源；`FileSource`/`UvcSource` 已加锁，改动时别绕过。
- 隐私：`dataset/` 会存游戏画面截图，不要提交或外传。
