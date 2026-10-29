import serial
import random
import time
import os
import json
import cv2
import numpy as np
import mss
import pyautogui
from pynput import keyboard

# ========== 配置 ==========
COM_PORT = "COM6"
BAUD_RATE = 115200
TEMPLATE_PATH = "fish.PNG"
MATCH_THRESHOLD = 0.50
CHANGE_THRESHOLD = 22  # 保留原参数；新检测使用以下专用阈值
CAST_WAIT = 2.2
FISHING_TIMEOUT = 17
CHECK_INTERVAL = 0.015
MONITOR_PAD = 40
SCALE_CACHE_PATH = "fish_scale.json"
SCALES = np.arange(0.50, 1.51, 0.05)
PIXEL_DIFF_THRESHOLD = 20
# CHANGE_RATIO_THRESHOLD = 0.18
# LOCAL_CHANGE_THRESHOLD = 35
# CONSECUTIVE_FRAMES = 2

CHANGE_RATIO_THRESHOLD = 0.08
LOCAL_CHANGE_THRESHOLD = 40
CONSECUTIVE_FRAMES = 2
# ==========================

running = True
ser = None
template = None
shot_id = 1
cached_scale = None
scaled_templates = {}

COLOR_1 = "#2A130F"
COLOR_2 = "#14172A"

COLOR_TOLERANCE = 10
COLOR_SEARCH_RADIUS = 20


def hex_to_bgr(hex_color):
    """HEX 颜色转 OpenCV BGR"""
    hex_color = hex_color.lstrip("#")

    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)

    return np.array([b, g, r], dtype=np.int16)


def color_mask(image, hex_color, tolerance=10):
    """查找指定颜色，支持颜色误差"""
    color = hex_to_bgr(hex_color)

    lower = np.clip(color - tolerance, 0, 255).astype(np.uint8)
    upper = np.clip(color + tolerance, 0, 255).astype(np.uint8)

    return cv2.inRange(image, lower, upper)

def connect_serial():
    global ser
    ser = serial.Serial(COM_PORT, BAUD_RATE, timeout=1)
    time.sleep(0.5)
    print(f"已连接 {COM_PORT}")


def send_cmd(cmd: str):
    ser.write((cmd + "\n").encode("utf-8"))
    ser.flush()
    print(f">> {cmd}")


def load_cached_scale():
    global cached_scale
    try:
        with open(SCALE_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("template") == os.path.basename(TEMPLATE_PATH) and data.get("shape") == list(template.shape):
            value = float(data["scale"])
            if 0.50 <= value <= 1.50:
                cached_scale = value
                print(f"已读取缓存缩放比例: {cached_scale:.2f}")
    except (OSError, ValueError, KeyError, TypeError):
        pass


def save_cached_scale(scale):
    try:
        with open(SCALE_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"template": os.path.basename(TEMPLATE_PATH),
                       "shape": list(template.shape), "scale": round(float(scale), 4)}, f)
    except OSError as e:
        print(f"缓存保存失败: {e}")


def get_scaled_template(scale):
    key = round(float(scale), 4)
    if key not in scaled_templates:
        tgray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        tw = max(1, round(tgray.shape[1] * key))
        th = max(1, round(tgray.shape[0] * key))
        scaled_templates[key] = cv2.resize(
            tgray, (tw, th),
            interpolation=cv2.INTER_AREA if key < 1 else cv2.INTER_LINEAR
        )
    return scaled_templates[key]


def grab_full_screen_and_save():
    """
    截取屏幕中间区域：
    左右各裁掉20%，上面10%，下面20%。

    返回：
        bgr：裁剪后的图像
        mon：裁剪区域在原始屏幕中的坐标
    """
    global shot_id
    os.makedirs("fish", exist_ok=True)

    with mss.mss() as sct:
        screen = sct.monitors[1]

        sw = screen["width"]
        sh = screen["height"]

        # 计算裁剪边界
        crop_left = int(sw * 0.20)
        crop_top = int(sh * 0.02)

        crop_width = int(sw * 0.50)
        crop_height = int(sh * 0.40)

        # 转换成屏幕绝对坐标
        mon = {
            "left": screen["left"] + crop_left,
            "top": screen["top"] + crop_top,
            "width": crop_width,
            "height": crop_height
        }

        img = np.array(sct.grab(mon))
        bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

        path = os.path.join("fish", f"{shot_id}.png")
        cv2.imwrite(path, bgr)

        # print(f"已截图: {path}")
        # print(
        #     f"搜索区域: {crop_width}x{crop_height}, "
        #     f"屏幕偏移: ({mon['left']}, {mon['top']})"
        # )

        shot_id += 1

        return bgr, mon

def find_bobber():
    global shot_id

    screen, mon = grab_full_screen_and_save()

    start_time = time.perf_counter()

    # 识别两种颜色
    mask1 = color_mask(
        screen, COLOR_1, COLOR_TOLERANCE
    )

    mask2 = color_mask(
        screen, COLOR_2, COLOR_TOLERANCE
    )

    # 第二种颜色在第一种颜色附近20像素内即可
    radius = COLOR_SEARCH_RADIUS

    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE,
        (radius * 2 + 1, radius * 2 + 1)
    )

    # 扩大第二种颜色的搜索范围
    expanded_mask2 = cv2.dilate(mask2, kernel)

    # 两种颜色在附近同时出现
    matches = cv2.bitwise_and(mask1, expanded_mask2)

    ys, xs = np.where(matches > 0)

    if len(xs) == 0:
        print("未找到符合双颜色条件的浮漂")
        return None

    # 取第一个符合条件的位置
    local_x = int(xs[0])
    local_y = int(ys[0])

    # 转换为原始屏幕坐标
    center_x = mon["left"] + local_x
    center_y = mon["top"] + local_y

    elapsed = (time.perf_counter() - start_time) * 1000

    print(
        f"双颜色识别成功: ({center_x}, {center_y}), "
        f"耗时: {elapsed:.1f}ms"
    )

    # # 保存标记截图
    # marked = screen.copy()

    # cv2.circle(
    #     marked,
    #     (local_x, local_y),
    #     15,
    #     (0, 0, 255),
    #     2
    # )

    # cv2.drawMarker(
    #     marked,
    #     (local_x, local_y),
    #     (0, 255, 0),
    #     cv2.MARKER_CROSS,
    #     25,
    #     2
    # )

    # os.makedirs("fish", exist_ok=True)

    # marked_path = os.path.join(
    #     "fish",
    #     f"marked_{shot_id - 1}.png"
    # )

    # cv2.imwrite(marked_path, marked)

    # print(f"标记截图: {marked_path}")

    # 返回兼容原 main() 的格式
    return center_x, center_y, 60, 60


def grab_region(left, top, width, height):
    with mss.mss() as sct:
        region = {"left": int(left), "top": int(top),
                  "width": int(width), "height": int(height)}
        img = np.array(sct.grab(region))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)


def detect_bobber_sinking(x, y, tw, th):
    """锁定浮漂中心及其下方的小区域，与初始帧比较；连续命中后返回 True。"""
    radius = max(12, min(tw, th) // 3)
    # 监控中心稍向下偏移，兼顾浮漂下沉区域
    center_y = y + radius // 3
    with mss.mss() as sct:
        mon = sct.monitors[1]
        left = max(mon["left"], x - radius)
        top = max(mon["top"], center_y - radius)
        right = min(mon["left"] + mon["width"], x + radius)
        bottom = min(mon["top"] + mon["height"], center_y + radius)
        region = {"left": int(left), "top": int(top),
                  "width": int(right - left), "height": int(bottom - top)}
        if region["width"] <= 0 or region["height"] <= 0:
            return False

        def capture():
            img = np.asarray(sct.grab(region))
            gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
            return cv2.GaussianBlur(gray, (5, 5), 0)

        baseline = capture()
        start = time.monotonic()
        consecutive = 0
        while running and time.monotonic() - start < FISHING_TIMEOUT:
            time.sleep(CHECK_INTERVAL)
            curr = capture()
            diff = cv2.absdiff(baseline, curr)
            changed_ratio = float(np.mean(diff > PIXEL_DIFF_THRESHOLD))
            local_change = float(np.percentile(diff, 90))
            if changed_ratio > CHANGE_RATIO_THRESHOLD and local_change > LOCAL_CHANGE_THRESHOLD:
                consecutive += 1
            else:
                consecutive = 0
            if consecutive >= CONSECUTIVE_FRAMES:
                print(f"检测到浮漂变化: ratio={changed_ratio:.3f}, P90={local_change:.1f}")
                return True
    return False


def on_press(key):
    global running
    if key == keyboard.Key.f8:
        running = False
        print("退出中...")
        return False


def main():
    global running, template
    # template = cv2.imread(TEMPLATE_PATH)
    # if template is None:
    #     print(f"找不到 {TEMPLATE_PATH}，请放在脚本同目录")
    #     return
    # print(f"模板尺寸: {template.shape[1]} x {template.shape[0]}")
    # load_cached_scale()
    # connect_serial()
    print("钓鱼脚本启动")
    print("流程: 下杆(c) → 等待 → 截图找浮漂 → 移动鼠标 → 监控变化 → 右键收杆")
    print("F8 = 退出")
    time.sleep(1.5)
    listener = keyboard.Listener(on_press=on_press)
    listener.start()
    try:
        while running:
            # send_cmd("c")    #发送esp32运行
            pyautogui.press('1')
            time.sleep(CAST_WAIT)
            if not running:
                break
            result = find_bobber()
            if result is None:
                print("本次没找到，重新抛竿")
                time.sleep(1.0)
                continue
            x, y, tw, th = result
            # send_cmd(f"g,{x},{y}")   #发送esp32运行
            # time.sleep(0.4)
            pyautogui.moveTo(x, y, duration=0.15)
            print(f"鼠标已移动到浮漂坐标: ({x}, {y})")
            time.sleep(0.2)
            print("开始高速监控浮漂...")
            hooked = detect_bobber_sinking(x, y, tw, th)
            if hooked and running:
                print("检测到浮漂变化 → 收杆")
                # send_cmd("r")    #发送esp32运行
                pyautogui.rightClick()
                time.sleep(random.uniform(1, 4))
                # time.sleep(1.6) 
            elif running:
                print("超时未上鱼，重新抛竿")
            time.sleep(0.8)
    finally:
        if ser is not None and ser.is_open:1
            # send_cmd("s")
            # ser.close()
        print("已结束")


if __name__ == "__main__":
    main()
