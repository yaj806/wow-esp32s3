"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Sequence

import cv2

from . import __version__
from .bot import Bot, StopSignal
from .capture import make_source
from .config import ConfigError, build_judge, load_config
from .dataset import recalibrate, suggest_colors
from .hid import Esp32Hid, HidError
from .judge.base import JudgeError
from .judge.chain import JudgeChain
from .log import FrameSaver, open_run_log
from .questions import ALL
from .safety import start_stop_hotkey, stop_hotkey_listener
from .supervisor import Supervisor


def _parse_box(text: str) -> list[int]:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("box 应为 x0,y0,x1,y1")
    try:
        return [int(float(p)) for p in parts]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"box 不是数字: {text}") from exc


def _build_hid(spec: str, cfg):
    if spec == "dry":
        from .hid import DryHid

        return DryHid()
    if spec.startswith("serial:"):
        port = spec.split(":", 1)[1]
        return Esp32Hid(port, cfg.hid.baud, cfg.hid.ack_timeout_s)
    raise ConfigError(f"未知 HID 传输: {spec}（用 dry 或 serial:<port>）")


def _build_chain(cfg):
    fast = build_judge(cfg.judge.fast, cfg.judge.yoloe)
    smart = build_judge(cfg.judge.smart)
    if fast is None and smart is None:
        return None
    return JudgeChain(fast=fast, smart=smart)


def _open_splash(cfg):
    if not cfg.audio.enabled:
        return None
    from . import audio as audio_mod

    if not audio_mod.available():
        raise ConfigError("[audio] enabled=true，但本机缺 sounddevice/PortAudio")
    detector = audio_mod.SplashDetector(cfg.audio.threshold_db, cfg.audio.cooldown_s)
    mic = audio_mod.MicSource(cfg.audio.device, cfg.audio.samplerate, detector)
    mic.start()
    return mic


# ---- 子命令 ----
def cmd_run(args) -> int:
    cfg = load_config(args.config)
    if args.capture:
        cfg.capture.source = args.capture
    if args.hid:
        cfg.hid.transport = args.hid
    if args.max_cycles is not None:
        if args.max_cycles < 1:
            raise ConfigError("--max-cycles 必须 ≥ 1")

    source = make_source(cfg.capture.source, cfg.capture.width, cfg.capture.height, cfg.capture.fps)
    hid = _build_hid(cfg.hid.transport, cfg)
    chain = _build_chain(cfg)
    splash = _open_splash(cfg)
    logger = open_run_log(cfg.log.dir)
    saver = FrameSaver(Path(cfg.log.dir) / "frames", cfg.log.save_frames, cfg.log.max_saved_frames)
    stop = StopSignal()
    hotkey = start_stop_hotkey(cfg.safety.stop_hotkey, stop)
    bot = Bot(
        cfg,
        source,
        hid,
        chain=chain,
        stop=stop,
        logger=logger,
        frame_saver=saver,
        splash=splash,
        rng=random.Random(),
    )
    supervisor = None
    if cfg.supervisor.enabled:
        supervisor = Supervisor(source, cfg, chain=chain, stop=stop, logger=logger)
        supervisor.start()
    reason = "error"
    try:
        reason = bot.run(max_cycles=args.max_cycles)
    finally:
        stop.request(reason)
        stop_hotkey_listener(hotkey)
        if supervisor is not None:
            supervisor.halt()
            supervisor.join(timeout=max(2.0, cfg.supervisor.interval_s + 1.0))
        if splash is not None:
            splash.close()
        source.close()
        hid.close()
        logger.close()
    return 1 if reason == "error" else 0


def cmd_snap(args) -> int:
    cfg = load_config(args.config)
    if args.capture:
        cfg.capture.source = args.capture
    source = make_source(cfg.capture.source, cfg.capture.width, cfg.capture.height, cfg.capture.fps)
    try:
        frame = source.read()
    finally:
        source.close()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out), frame):
        print(f"写图失败: {out}", file=sys.stderr)
        return 1
    print(f"已保存 {out} ({frame.shape[1]}x{frame.shape[0]})")
    return 0


def cmd_calibrate_colors(args) -> int:
    image = cv2.imread(args.image)
    if image is None:
        print(f"读不到图片: {args.image}", file=sys.stderr)
        return 1
    colors, tol = suggest_colors(image, _parse_box(args.box))
    print("建议配置：")
    print(f"colors = [{', '.join(chr(34) + c + chr(34) for c in colors)}]")
    print(f"tolerance = {tol}")
    return 0


def _pick_backend(cfg, tier: str):
    if tier == "fast":
        if cfg.judge.fast is None:
            raise ConfigError("配置里没有 [judge.fast]")
        return cfg.judge.fast
    if cfg.judge.smart is not None:
        return cfg.judge.smart
    if cfg.judge.fast is not None:
        return cfg.judge.fast
    raise ConfigError("配置里没有任何 judge 后端")


def cmd_probe_judge(args) -> int:
    cfg = load_config(args.config)
    backend = _pick_backend(cfg, args.tier)
    judge = build_judge(backend)
    image = None
    if args.image:
        image = cv2.imread(args.image)
        if image is None:
            print(f"读不到图片: {args.image}", file=sys.stderr)
            return 1
    t0 = time.monotonic()
    try:
        answers = judge.ask(image, {"task": "probe"}, ALL)
    except Exception as exc:  # noqa: BLE001
        print(f"判定失败: {exc}", file=sys.stderr)
        return 1
    elapsed = (time.monotonic() - t0) * 1000.0
    print(f"backend = {judge!r}")
    for q in ALL:
        print(f"{q.id}: {json.dumps(answers[q.id], ensure_ascii=False)}")
    print(f"耗时 {elapsed:.0f} ms")
    return 0


def cmd_probe_yoloe(args) -> int:
    cfg = load_config(args.config)
    y = cfg.judge.yoloe
    if not y.prompt_image or not y.prompt_boxes:
        print("配置里缺少 [judge.yoloe] prompt_image / prompt_boxes", file=sys.stderr)
        return 2
    image = cv2.imread(args.image)
    if image is None:
        print(f"读不到图片: {args.image}", file=sys.stderr)
        return 1
    from .judge.yoloe import YoloeJudge

    judge = YoloeJudge(
        weights=y.weights,
        prompt_image=y.prompt_image,
        prompt_boxes=y.prompt_boxes,
        conf=y.conf,
        device=y.device,
        present_threshold=y.present_threshold,
    )
    t0 = time.monotonic()
    try:
        dets = judge.detections(image)
    except Exception as exc:  # noqa: BLE001
        print(f"YOLOE 检测失败: {exc}", file=sys.stderr)
        return 1
    elapsed = (time.monotonic() - t0) * 1000.0
    print(f"backend = {judge!r}")
    print(f"device = {y.device}")
    print(f"present_threshold = {y.present_threshold}")
    if not dets:
        print("未检出目标")
    for x0, y0, x1, y1, score in dets:
        print(
            f"box = [{x0:.4f}, {y0:.4f}, {x1:.4f}, {y1:.4f}] "
            f"confidence = {score:.4f}"
        )
    if dets:
        best = max(dets, key=lambda d: d[4])
        print(f"best_confidence = {best[4]:.4f}")
    print(f"耗时 {elapsed:.0f} ms")
    return 0


def cmd_recalibrate(args) -> int:
    cfg = load_config(args.config)
    result = recalibrate(args.dataset, cfg)
    print(result.as_config_snippet())
    print(f"样本数: {result.sample_count}")
    print(f"旧参数命中率: {result.old_rate:.0%}")
    print(f"新参数命中率: {result.new_rate:.0%}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fishbot", description="wow-esp32s3 DGX 上位机")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="跑钓鱼主循环")
    run.add_argument("--config", required=True)
    run.add_argument("--capture", help="file:<path> | uvc:<dev>")
    run.add_argument("--hid", help="dry | serial:<port>")
    run.add_argument("--max-cycles", type=int)
    run.set_defaults(func=cmd_run)

    snap = sub.add_parser("snap", help="存一帧用于标定")
    snap.add_argument("--config", required=True)
    snap.add_argument("--out", required=True)
    snap.add_argument("--capture")
    snap.set_defaults(func=cmd_snap)

    cal = sub.add_parser("calibrate-colors", help="输出框内两种主色与建议容差")
    cal.add_argument("--image", required=True)
    cal.add_argument("--box", required=True, help="x0,y0,x1,y1")
    cal.set_defaults(func=cmd_calibrate_colors)

    probe = sub.add_parser("probe-judge", help="对一张图问全部问题")
    probe.add_argument("--config", required=True)
    probe.add_argument("--image", required=True)
    probe.add_argument("--tier", choices=["fast", "smart"], default="smart")
    probe.set_defaults(func=cmd_probe_judge)

    pyoloe = sub.add_parser("probe-yoloe", help="用视觉提示试 YOLOE 检测")
    pyoloe.add_argument("--config", required=True)
    pyoloe.add_argument("--image", required=True)
    pyoloe.set_defaults(func=cmd_probe_yoloe)

    rec = sub.add_parser("recalibrate", help="用数据集重标定颜色")
    rec.add_argument("--dataset", required=True)
    rec.add_argument("--config", required=True)
    rec.set_defaults(func=cmd_recalibrate)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, FileNotFoundError, OSError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except HidError as exc:
        print(f"HID 错误: {exc}", file=sys.stderr)
        return 2
    except JudgeError as exc:
        print(f"判定错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130
