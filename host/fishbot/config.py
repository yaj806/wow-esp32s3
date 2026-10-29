"""配置：全部阈值与参数来自 TOML，函数里不写死。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """配置缺失或自相矛盾。"""


@dataclass
class CaptureConfig:
    source: str = "uvc:/dev/video0"
    width: int = 1920
    height: int = 1080
    fps: int = 60


@dataclass
class HidConfig:
    transport: str = "serial:/dev/ttyUSB0"
    baud: int = 115200
    ack_timeout_s: float = 3.0


@dataclass
class AudioConfig:
    enabled: bool = False
    device: str | None = None
    samplerate: int = 44100
    threshold_db: float = -20.0
    cooldown_s: float = 1.0


@dataclass
class RulesConfig:
    roi: list[int] | None = None
    colors: list[str] = field(default_factory=lambda: ["#2A130F", "#14172A"])
    tolerance: int = 10
    search_radius: int = 20
    min_area: int = 20
    max_area: int = 2000
    pixel_thr: int = 20
    ratio_thr: float = 0.08
    p90_thr: float = 40.0
    consecutive: int = 2
    whisper_color: str = "#FF00FF"
    whisper_tolerance: int = 30
    whisper_min_pixels: int = 40
    chat_roi: list[int] | None = None
    frozen_thr: float = 2.0
    frozen_s: float = 8.0


@dataclass
class BotConfig:
    reel_mode: str = "click"  # click | interact_key
    bite_source: str = "diff"  # diff | audio | either
    interact_key: str = "e"
    aim_mode: str = "abs"  # abs | homing
    aim_settle_ms: int = 200
    settle_s: float = 2.2
    fishing_timeout_s: float = 17.0
    max_locate_failures: int = 3
    max_runtime_min: float = 15.0
    monitor_interval_s: float = 0.03
    locate_retry_s: float = 1.0
    monitor_pad: int = 40


@dataclass
class HumanizeConfig:
    enabled: bool = True
    reaction_median_s: float = 0.35
    reaction_sigma: float = 0.45
    reaction_min_s: float = 0.12
    reaction_max_s: float = 1.5
    press_ms_min: int = 60
    press_ms_max: int = 110
    path_step_px: float = 40.0
    path_speed_px_s: float = 1200.0
    path_min_points: int = 6
    path_max_points: int = 30
    path_min_s: float = 0.08
    path_max_s: float = 0.6
    path_arc_px: float = 6.0
    jitter_rel: float = 0.15
    pause_prob: float = 0.12
    pause_min_s: float = 0.2
    pause_max_s: float = 1.2


@dataclass
class BackendConfig:
    type: str = "openai"  # systemone | openai
    base_url: str = "http://127.0.0.1:8890/v1"
    model: str = "local-main"
    api_key_env: str | None = None
    supports_images: bool = True
    supports_box: bool = True
    timeout_s: float = 20.0
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass
class JudgeConfig:
    tier: str = "fast_then_smart"
    fast: BackendConfig | None = None
    smart: BackendConfig | None = None
    yoloe: "YoloeConfig" = field(default_factory=lambda: YoloeConfig())


@dataclass
class YoloeConfig:
    weights: str = "yoloe-11s-seg.pt"
    prompt_image: str = ""
    prompt_boxes: list[list[float]] = field(default_factory=list)
    conf: float = 0.25
    device: str = "cpu"
    present_threshold: float = 0.5


@dataclass
class SafetyConfig:
    stop_hotkey: str | None = None


@dataclass
class SupervisorConfig:
    enabled: bool = True
    interval_s: float = 3.0


@dataclass
class DatasetConfig:
    enabled: bool = True
    dir: str = "dataset"


@dataclass
class LogConfig:
    dir: str = "runs"
    save_frames: bool = False
    max_saved_frames: int = 200


@dataclass
class Config:
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    hid: HidConfig = field(default_factory=HidConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    rules: RulesConfig = field(default_factory=RulesConfig)
    bot: BotConfig = field(default_factory=BotConfig)
    humanize: HumanizeConfig = field(default_factory=HumanizeConfig)
    judge: JudgeConfig = field(default_factory=JudgeConfig)
    supervisor: SupervisorConfig = field(default_factory=SupervisorConfig)
    dataset: DatasetConfig = field(default_factory=DatasetConfig)
    log: LogConfig = field(default_factory=LogConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)

    def validate(self) -> None:
        if self.bot.reel_mode not in {"click", "interact_key"}:
            raise ConfigError(f"bot.reel_mode 非法: {self.bot.reel_mode}")
        if self.bot.bite_source not in {"diff", "audio", "either"}:
            raise ConfigError(f"bot.bite_source 非法: {self.bot.bite_source}")
        if self.bot.aim_mode not in {"abs", "homing"}:
            raise ConfigError(f"bot.aim_mode 非法: {self.bot.aim_mode}")
        if len(self.rules.colors) < 2:
            raise ConfigError("rules.colors 需要两种颜色")
        if self.audio.threshold_db > 0:
            raise ConfigError("audio.threshold_db 应为负值（dBFS）")
        if self.judge.fast is not None and self.judge.fast.type == "yoloe":
            if not self.judge.yoloe.prompt_image:
                raise ConfigError("[judge.fast] type=yoloe 需要 [judge.yoloe] prompt_image")
            if not self.judge.yoloe.prompt_boxes:
                raise ConfigError("[judge.fast] type=yoloe 需要 [judge.yoloe] prompt_boxes")


def _build(cls, data: dict[str, Any]):
    allowed = {f for f in cls.__dataclass_fields__}
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"{cls.__name__} 有未知字段: {sorted(unknown)}")
    return cls(**data)


def _backend(data: dict[str, Any] | None) -> BackendConfig | None:
    return None if data is None else _build(BackendConfig, data)


def load_config(path: str | Path) -> Config:
    p = Path(path)
    with p.open("rb") as fh:
        data = tomllib.load(fh)

    known = {
        "capture",
        "hid",
        "audio",
        "rules",
        "bot",
        "humanize",
        "judge",
        "supervisor",
        "dataset",
        "log",
        "safety",
    }
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"配置有未知段: {sorted(unknown)}")

    judge_raw = dict(data.get("judge", {}))
    fast = _backend(judge_raw.pop("fast", None))
    smart = _backend(judge_raw.pop("smart", None))
    yoloe = _build(YoloeConfig, judge_raw.pop("yoloe", {}))
    cfg = Config(
        capture=_build(CaptureConfig, data.get("capture", {})),
        hid=_build(HidConfig, data.get("hid", {})),
        audio=_build(AudioConfig, data.get("audio", {})),
        rules=_build(RulesConfig, data.get("rules", {})),
        bot=_build(BotConfig, data.get("bot", {})),
        humanize=_build(HumanizeConfig, data.get("humanize", {})),
        judge=_build(JudgeConfig, judge_raw),
        supervisor=_build(SupervisorConfig, data.get("supervisor", {})),
        dataset=_build(DatasetConfig, data.get("dataset", {})),
        log=_build(LogConfig, data.get("log", {})),
        safety=_build(SafetyConfig, data.get("safety", {})),
    )
    cfg.judge.fast = fast
    cfg.judge.smart = smart
    cfg.judge.yoloe = yoloe
    if cfg.safety.stop_hotkey == "":
        cfg.safety.stop_hotkey = None
    cfg.validate()
    return cfg


def build_judge(backend: BackendConfig | None, yoloe: YoloeConfig | None = None):
    """按配置构造后端；api_key 只从环境变量读。"""
    if backend is None:
        return None
    if backend.type == "systemone":
        from .judge.systemone import SystemOneJudge

        return SystemOneJudge(
            base_url=backend.base_url,
            model=backend.model,
            api_key_env=backend.api_key_env,
            supports_images=backend.supports_images,
            supports_box=backend.supports_box,
            timeout_s=backend.timeout_s,
        )
    if backend.type == "openai":
        from .judge.openai_vlm import OpenAIVisionJudge

        return OpenAIVisionJudge(
            base_url=backend.base_url,
            model=backend.model,
            api_key_env=backend.api_key_env,
            timeout_s=backend.timeout_s,
            extra_body=backend.extra_body,
        )
    if backend.type == "yoloe":
        from .judge.yoloe import YoloeJudge

        if yoloe is None:
            raise ConfigError("[judge.fast] type=yoloe 缺少 [judge.yoloe] 配置")
        return YoloeJudge(
            weights=yoloe.weights,
            prompt_image=yoloe.prompt_image,
            prompt_boxes=yoloe.prompt_boxes,
            conf=yoloe.conf,
            device=yoloe.device,
            present_threshold=yoloe.present_threshold,
        )
    raise ConfigError(f"未知 judge 类型: {backend.type}")
