
#include <Arduino.h>
#include "USB.h"
#include "USBHIDKeyboard.h"
#include "USBHIDMouse.h"

USBHIDKeyboard Keyboard;
USBHIDMouse Mouse;

// 鼠标分步移动
void mouseMoveSteps(int x, int y, int stepSize = 10, int stepDelay = 3)
{
    stepSize = constrain(stepSize, 1, 127);
    stepDelay = max(stepDelay, 0);

    while (x != 0 || y != 0)
    {
        int dx = constrain(x, -stepSize, stepSize);
        int dy = constrain(y, -stepSize, stepSize);

        Mouse.move(dx, dy);

        x -= dx;
        y -= dy;

        delay(stepDelay);
    }
}


// 鼠标移动到指定屏幕坐标
void mouseMoveTo(int x, int y, int screenWidth, int screenHeight)
{
    if (screenWidth <= 0 || screenHeight <= 0)
        return;

    // 限制目标坐标
    x = constrain(x, 0, screenWidth - 1);
    y = constrain(y, 0, screenHeight - 1);

    // 1. 快速归零到左上角
    mouseMoveSteps(
        -screenWidth * 2,
        -screenHeight * 2,
        127,
        1
    );

    delay(1000);

    // 2. 坐标补偿（根据实际测试结果）
  const float scaleX = 0.925000f;
  const float scaleY = 0.865000f;

    int moveX = round(x * scaleX);
    int moveY = round(y * scaleY);

     Serial.printf("moveX %d,%d",moveX,moveY);

    // 3. 慢速移动到目标
    mouseMoveSteps(
        moveX,
        moveY,
        3,
        2
    );
}

void setup() {
  Serial.begin(115200);

  Keyboard.begin();
  Mouse.begin();
  USB.begin();

  delay(3000);
  Serial.println("Fishing ready");

  //mouseMoveTo(1079, 653, 2240, 1400); 
  //Serial.println("移动完成");
}

void loop() {
  if (!Serial.available()) {
    delay(5);
    return;
  }

  String line = Serial.readStringUntil('\n');
  line.trim();

  if (line.length() == 0) {
    return;
  }

  // c = 下杆：按下数字 1
  if (line == "c" || line == "C") {
    Keyboard.press('1');
    delay(80);
    Keyboard.release('1');

    Serial.println("cast");
  }

  // r = 右键收杆
  else if (line == "r" || line == "R") {
    Mouse.click(MOUSE_RIGHT);

    Serial.println("reel");
  }
  else if (line.startsWith("g,")) {
    int p1 = line.indexOf(',', 2);
    int p2 = line.indexOf(',', p1 + 1);
    int p3 = line.indexOf(',', p2 + 1);

    if (p1 > 0 && p2 > p1 && p3 > p2) {
        int x = line.substring(2, p1).toInt();
        int y = line.substring(p1 + 1, p2).toInt();
        int width = line.substring(p2 + 1, p3).toInt();
        int height = line.substring(p3 + 1).toInt();

        mouseMoveTo(x, y, width, height);
        Serial.printf("move %d,%d,%d,%d\n", x, y,width,height);
    }
  }
  // m,x,y = 相对移动（可选测试功能）
  else if (line.startsWith("m,")) {
    int x, y;

    if (sscanf(line.c_str(), "m,%d,%d", &x, &y) == 2) {
      mouseMoveSteps(x, y,10,3);
      Serial.printf("move %d,%d\n", x, y);
    }
  }

  // s = 释放所有键盘按键
  else if (line == "s" || line == "S") {
    Keyboard.releaseAll();

    Serial.println("stop");
  }

  else {
    Serial.println("unknown command");
  }
}