通过esp32模拟键盘鼠标动作

src/main.cpp 负责接收命令，然后通过usb发送

src/fish.py  负责捕获浮漂坐标，发送指令给esp32
