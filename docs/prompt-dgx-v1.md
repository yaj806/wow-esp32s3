# 施工提示词：wow-esp32s3 DGX 版 v1

工作目录：`/home/roy/wow-esp32s3`，分支 `dgx`（已检出）。

## 唯一权威
`docs/spec-dgx.md`。先完整读一遍。spec 没写的不要加；与 spec 冲突或做不到的，写进进度文件并停在该项，不要自行改设计。

## 进度文件
`/tmp/wow-dgx-progress.md`：每完成一个步骤追加一段：做了什么、跑了什么命令、**原样贴输出**（尾部 30 行以内）。最后一段写「验收结果」，逐条对应 spec §12，每条贴原样输出。

## 步骤（按顺序，每步一个提交）
1. 建 `host/` 骨架、`pyproject.toml`、`.gitignore` 更新；`python3 -m venv host/.venv`，装依赖与 pytest。
2. 先写测试再写实现（TDD），按模块推进：`rules` → `audio`(纯函数部分) → `hid` → `judge/*` → `decide` → `humanize` → `dataset` → `capture` → `bot`/`supervisor` → `cli` → `log`。
3. 固件：改 `platformio.ini` 与 `src/main.cpp`（spec §2）。PlatformIO 装进 `host/.venv`（`pip install platformio`），`pio run` 编译通过。
4. `host/README.md`（中文，简洁）与根目录 `AGENTS.md`。
5. 跑 spec §12 全部验收，结果写进进度文件。

## 硬性禁止
- 禁止 `git push`、禁止改 main 分支、禁止 rebase/改写历史。
- 禁止修改 `src/fish.py`。
- 禁止调用 TypeSafe 云端、禁止读取或使用 `TYPESAFE_API_KEY`（SystemOne 后端只用本地假 HTTP 服务测试）。
- 禁止 `sudo`、apt 安装、修改系统配置；缺系统库（如 PortAudio）时保持音频为可选，测试不依赖它，并在进度文件说明。
- 禁止停止、重启或修改本机任何服务与 docker 容器。`http://127.0.0.1:8890/v1` 的 `local-main` 只允许在验收第 4 条用于少量请求（≤5 次）。
- 不在仓库外写文件（`/tmp/wow-dgx-progress.md`、pip/PlatformIO 自身缓存除外）。

## 完成标准
spec §12 五条全部满足，并在进度文件贴出证据。任何一条没达到，就写明「未完成」和原因，不要写「完成」。
