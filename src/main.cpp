// ESP32-S3 固件：USB HID 键鼠 + UART 控制口，协议 v2。
//
// 每条命令一行（'\n' 结尾），每条命令恰好回复一行：
//   成功  ok <命令字>
//   失败  err <原因>
// 动作完成后才回复。
//
// 命令：p / c[,hold] / k,<键名>[,hold] / r[,hold] / a,x,y /
//       g,x,y,w,h / m,dx,dy / s
// 键名：单个可打印 ASCII 字符，或 esc space enter tab f1..f12。
// 物理急停：BOOT（GPIO0）按一下切换 halted，halted 时释放全部键鼠，
//           除 p 外一律 err halted（p 回复 ok p v2 halted）。

#include <Arduino.h>
#include "USB.h"
#include "USBHIDKeyboard.h"
#include "USBHIDMouse.h"

USBHIDKeyboard Keyboard;
USBHIDMouse Mouse;
USBHIDAbsoluteMouse AbsMouse;

static const uint8_t BOOT_BUTTON_PIN = 0;
static const uint16_t DEFAULT_HOLD_MS = 80;
static const uint16_t MIN_HOLD_MS = 10;
static const uint16_t MAX_HOLD_MS = 2000;

static bool halted = false;

// ---- 回复 ----
static void replyOk(const char *cmd)
{
    Serial.print("ok ");
    Serial.println(cmd);
}

static void replyHaltedPing()
{
    Serial.println("ok p v2 halted");
}

static void replyErr(const char *why)
{
    Serial.print("err ");
    Serial.println(why);
}

// ---- 安全释放 ----
static void releaseEverything()
{
    Keyboard.releaseAll();
    Mouse.release(MOUSE_ALL);
    AbsMouse.release(MOUSE_ALL);
}

// ---- BOOT 键：物理急停 ----
static void pollBootButton()
{
    static int lastReading = HIGH;
    static unsigned long lastChange = 0;

    int reading = digitalRead(BOOT_BUTTON_PIN); // INPUT_PULLUP：按下为 LOW
    if (reading != lastReading) {
        lastChange = millis();
        lastReading = reading;
    }
    if ((millis() - lastChange) < 30) {
        return; // 去抖
    }
    static int stable = HIGH;
    if (reading != stable) {
        stable = reading;
        if (stable == LOW) {
            halted = !halted;
            if (halted) {
                releaseEverything();
            }
        }
    }
}

// ---- 参数解析 ----
// 返回逗号分隔字段数，最多 maxFields 个。
static int splitFields(const String &line, String *out, int maxFields)
{
    int n = 0;
    int start = 0;
    while (n < maxFields) {
        int comma = line.indexOf(',', start);
        if (comma < 0) {
            out[n++] = line.substring(start);
            break;
        }
        out[n++] = line.substring(start, comma);
        start = comma + 1;
    }
    return n;
}

static bool parseInt(const String &s, long &value)
{
    if (s.length() == 0) {
        return false;
    }
    char *end = nullptr;
    long v = strtol(s.c_str(), &end, 10);
    if (end == s.c_str() || *end != '\0') {
        return false;
    }
    value = v;
    return true;
}

static bool parseHold(const String &s, uint16_t &hold)
{
    if (s.length() == 0) {
        hold = DEFAULT_HOLD_MS;
        return true;
    }
    long v = 0;
    if (!parseInt(s, v) || v < MIN_HOLD_MS || v > MAX_HOLD_MS) {
        return false;
    }
    hold = (uint16_t)v;
    return true;
}

// ---- 键名 ----
static bool keycodeFromName(const String &name, uint8_t &code)
{
    if (name.length() == 1) {
        uint8_t c = (uint8_t)name[0];
        if (c >= 0x20 && c < 0x7F) {
            code = c;
            return true;
        }
        return false;
    }
    if (name == "esc") {
        code = KEY_ESC;
    } else if (name == "space") {
        code = KEY_SPACE;
    } else if (name == "enter") {
        code = KEY_RETURN;
    } else if (name == "tab") {
        code = KEY_TAB;
    } else if (name.length() >= 2 && name[0] == 'f') {
        long n = 0;
        if (!parseInt(name.substring(1), n) || n < 1 || n > 12) {
            return false;
        }
        code = (uint8_t)(KEY_F1 + (n - 1));
    } else {
        return false;
    }
    return true;
}

static void tapKey(uint8_t code, uint16_t holdMs)
{
    Keyboard.press(code);
    delay(holdMs);
    Keyboard.release(code);
}

static void rightClick(uint16_t holdMs)
{
    Mouse.press(MOUSE_RIGHT);
    delay(holdMs);
    Mouse.release(MOUSE_RIGHT);
}

// ---- 相对鼠标（沿用原版的分步移动）----
static void mouseMoveSteps(long x, long y, int stepSize = 10, int stepDelay = 3)
{
    stepSize = constrain(stepSize, 1, 127);
    stepDelay = max(stepDelay, 0);

    while (x != 0 || y != 0) {
        int dx = constrain((int)x, -stepSize, stepSize);
        int dy = constrain((int)y, -stepSize, stepSize);
        Mouse.move(dx, dy);
        x -= dx;
        y -= dy;
        delay(stepDelay);
    }
}

// 保留朋友的归零 + 比例补偿算法，只把归零后的等待从 1000ms 降到 100ms。
static void mouseMoveTo(long x, long y, int screenWidth, int screenHeight)
{
    if (screenWidth <= 0 || screenHeight <= 0) {
        return;
    }
    x = constrain(x, 0, screenWidth - 1);
    y = constrain(y, 0, screenHeight - 1);

    mouseMoveSteps(-screenWidth * 2L, -screenHeight * 2L, 127, 1);
    delay(100);

    const float scaleX = 0.925000f;
    const float scaleY = 0.865000f;
    long moveX = round(x * scaleX);
    long moveY = round(y * scaleY);
    mouseMoveSteps(moveX, moveY, 3, 2);
}

// ---- 主循环 ----
void setup()
{
    Serial.begin(115200);
    pinMode(BOOT_BUTTON_PIN, INPUT_PULLUP);

    Keyboard.begin();
    Mouse.begin();
    AbsMouse.begin();
    USB.begin();

    delay(1500); // 等 USB 枚举完成；不打印，避免污染协议
}

void loop()
{
    pollBootButton();

    if (!Serial.available()) {
        delay(5);
        return;
    }

    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) {
        return;
    }

    String f[6];
    int n = splitFields(line, f, 6);
    const String cmd = f[0];

    if (cmd == "p" || cmd == "P") {
        if (halted) {
            replyHaltedPing();
        } else {
            Serial.println("ok p v2");
        }
        return;
    }

    if (halted) {
        replyErr("halted");
        return;
    }

    if (cmd == "c" || cmd == "C") {
        uint16_t hold = DEFAULT_HOLD_MS;
        if (n >= 2 && !parseHold(f[1], hold)) {
            replyErr("bad hold");
            return;
        }
        tapKey('1', hold);
        replyOk("c");
        return;
    }

    if (cmd == "k" || cmd == "K") {
        if (n < 2) {
            replyErr("bad key");
            return;
        }
        uint8_t code = 0;
        if (!keycodeFromName(f[1], code)) {
            replyErr("bad key");
            return;
        }
        uint16_t hold = DEFAULT_HOLD_MS;
        if (n >= 3 && !parseHold(f[2], hold)) {
            replyErr("bad hold");
            return;
        }
        tapKey(code, hold);
        replyOk("k");
        return;
    }

    if (cmd == "r" || cmd == "R") {
        uint16_t hold = DEFAULT_HOLD_MS;
        if (n >= 2 && !parseHold(f[1], hold)) {
            replyErr("bad hold");
            return;
        }
        rightClick(hold);
        replyOk("r");
        return;
    }

    if (cmd == "a" || cmd == "A") {
        long x = 0, y = 0;
        if (n < 3 || !parseInt(f[1], x) || !parseInt(f[2], y)) {
            replyErr("bad coords");
            return;
        }
        x = constrain(x, 0, 32767);
        y = constrain(y, 0, 32767);
        AbsMouse.move((int16_t)x, (int16_t)y);
        replyOk("a");
        return;
    }

    if (cmd == "g" || cmd == "G") {
        long x, y, w, h;
        if (n < 5 || !parseInt(f[1], x) || !parseInt(f[2], y) ||
            !parseInt(f[3], w) || !parseInt(f[4], h)) {
            replyErr("bad coords");
            return;
        }
        if (w <= 0 || h <= 0) {
            replyErr("bad size");
            return;
        }
        mouseMoveTo(x, y, (int)w, (int)h);
        replyOk("g");
        return;
    }

    if (cmd == "m" || cmd == "M") {
        long dx, dy;
        if (n < 3 || !parseInt(f[1], dx) || !parseInt(f[2], dy)) {
            replyErr("bad coords");
            return;
        }
        mouseMoveSteps(dx, dy, 10, 3);
        replyOk("m");
        return;
    }

    if (cmd == "s" || cmd == "S") {
        releaseEverything();
        replyOk("s");
        return;
    }

    replyErr("unknown command");
}
