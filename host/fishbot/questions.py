"""所有问模型的措辞都集中在这里，后端与流程只引用常量。"""

from __future__ import annotations

from .judge.base import Box, Choice, Noul

_IMAGE = "画面是《魔兽世界》的游戏截图。"

BOBBER_PRESENT = Noul(
    id="bobber_present",
    instructions=f"{_IMAGE}判断画面里水面上是否有一个钓鱼浮标（鱼漂）。",
    criteria_true="水面上能看到浮标本体：红白/双色的小浮子，通常带一条钓线。",
    criteria_false="水面上没有浮标，或只有波纹、倒影、草丛等别的东西。",
)

BOBBER_BOX = Box(
    id="bobber_box",
    instructions=f"{_IMAGE}给出钓鱼浮标的外接框，坐标用图像宽高的分数表示（0–1）。",
)

SCREEN_STATE = Choice(
    id="screen_state",
    instructions=f"{_IMAGE}判断当前画面属于哪种状态。",
    options={
        "fishing_normal": "正常钓鱼：角色站在水边，浮标在水面上，没有弹窗或战斗。",
        "bags_full_message": "屏幕中央或聊天框出现『背包已满』一类提示文字。",
        "in_combat": "角色处于战斗中：有敌人、技能特效、血条或战斗提示。",
        "dialog_or_popup_open": "有对话框、确认框、任务窗口或其他弹窗遮挡画面。",
        "disconnected_or_login_screen": "掉线提示、登录界面、选区界面或与游戏世界断开。",
        "loading_screen": "读条加载画面、黑屏或过场动画。",
    },
)

WHISPER_VISIBLE = Noul(
    id="whisper_visible",
    instructions=f"{_IMAGE}看聊天框，判断是否有一条新的私聊（密语）消息。",
    criteria_true="聊天框里出现私聊格式的消息，例如『[某人]密语你：…』或私聊专用颜色的一行文字。",
    criteria_false="聊天框里只有系统消息、队伍/公会/综合频道，或没有新消息。",
)

CURSOR_ON_BOBBER = Noul(
    id="cursor_on_bobber",
    instructions=f"{_IMAGE}鼠标指针是否停在钓鱼浮标上，并且指针变成可互动的形状（如齿轮、手形）。",
    criteria_true="指针位于浮标像素范围内，且显示为可互动光标。",
    criteria_false="指针不在浮标上，或仍是普通箭头。",
)

ALL = [BOBBER_PRESENT, BOBBER_BOX, SCREEN_STATE, WHISPER_VISIBLE, CURSOR_ON_BOBBER]
