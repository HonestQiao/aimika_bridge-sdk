# aimika_bridge —— 威芯米 AI 米卡 Python SDK

> 让AI米卡成为AI时代第一快全功能的小小开发板

用 Python 或命令行操控 AI 米卡（CN2710）：点亮 OLED、放音乐、等按键、读传感器。
画面和音乐都在电脑上生成，板子上的固件（`aimika_bridge`）只负责执行，所以中文、图片、复杂旋律都不占单片机资源。

- Python ≥ 3.9，依赖只有 `pyserial` 和 `Pillow`
- 没有板子也能跑：内置模拟器
- 配套固件：[aimika_bridge-firmware](https://github.com/HonestQiao/aimika_bridge-firmware)（Gitee 镜像：<https://gitee.com/honestqiao/aimika_bridge-firmware>）（源码、发布版 hex、烧录脚本）

![AI 米卡开发板全貌](https://raw.githubusercontent.com/HonestQiao/aimika_bridge-sdk/main/docs/board_overview.jpg)

## 安装

SDK 以源码方式安装，GitHub 与 Gitee 均可，任选其一（国内推荐 Gitee）。

**macOS / Linux**

```bash
git clone https://github.com/HonestQiao/aimika_bridge-sdk.git
# 或国内镜像：git clone https://gitee.com/honestqiao/aimika_bridge-sdk.git
cd aimika_bridge-sdk
python3 -m venv .venv          # 创建虚拟环境（只需一次）
source .venv/bin/activate      # 激活：提示符前出现 (.venv)
pip install -e .               # 需要 MCP 时改用 pip install -e ".[mcp]"
aimika_bridge --sim doctor     # 自检：不碰板子
```

**Windows（PowerShell）**

```powershell
git clone https://github.com/HonestQiao/aimika_bridge-sdk.git
# 或国内镜像：git clone https://gitee.com/honestqiao/aimika_bridge-sdk.git
cd aimika_bridge-sdk
py -m venv .venv
.\.venv\Scripts\Activate.ps1   # 激活：提示符前出现 (.venv)
pip install -e .               # 需要 MCP 时改用 pip install -e ".[mcp]"
aimika_bridge --sim doctor
```

> `.venv` 就是上面 `python3 -m venv .venv`（Windows 为 `py -m venv .venv`）创建的虚拟环境，把依赖装在项目目录内、不污染系统 Python。只需创建一次；每次新开终端都要先激活，看到提示符前的 `(.venv)` 即为成功，此后所有示例直接写 `python ...`、`aimika_bridge ...` 即可；用 `deactivate` 退出。
>
> Windows 若激活时提示"禁止运行脚本"，可改用 CMD 执行 `.venv\Scripts\activate.bat`，或在 PowerShell 先运行 `Set-ExecutionPolicy -Scope Process RemoteSigned` 再激活。
> 完整使用文档：<https://github.com/HonestQiao/aimika_bridge-docs> ｜ <https://gitee.com/honestqiao/aimika_bridge-docs>

**连接真板**——板子上需要 **aimika_bridge v1.2.0** 固件，见 [固件仓库](https://github.com/HonestQiao/aimika_bridge-firmware)（Gitee 镜像：<https://gitee.com/honestqiao/aimika_bridge-firmware>）（SDK 不随包附带固件，发布版 hex 统一由固件仓库提供）：

- **SNAP 烧录**：`aimika_bridge_v1.2.0.hex`，用 MPLAB SNAP 烧一次，步骤见固件仓库 `flash.sh`（读 ID → 烧录 → 再烧一次作 SNAP 复位 → 读回校验）；
- **Type-C 串口烧录（可选）**：先经 SNAP 烧入一次 [aimika-bootloader](https://github.com/HonestQiao/aimika-bootloader) 引导块（`aimika_bootloader_v1.0.0.hex`），之后用固件仓库的 `flash_app.py` 烧 `aimika_bridge_v1.2.0_app.hex`（`0x0800` 起，约 18 秒，按提示按一下 AN1 复位键），顶栏出现 `BL` 标记即表示经引导块启动。

两份 hex 不能混用：SNAP 用 `aimika_bridge_v1.2.0.hex`（`0x0000` 起），串口用 `aimika_bridge_v1.2.0_app.hex`（`0x0800` 起）。完整说明见固件仓库 README 与[使用文档](https://github.com/HonestQiao/aimika_bridge-docs)。

```bash
aimika_bridge doctor                            # 自检：环境、串口、板子、固件、延迟
```

`aimika_bridge doctor` 报"固件……这个版本的 SDK 要协议 1"就是板上的固件太旧。

## 十分钟上手

```python
from aimika_bridge import Aimika_bridge

with Aimika_bridge() as b:                             # 自动找板子（USB VID:PID 04D8:00DD）并握手
    b.oled.text("你好，米卡", size=20).show()  # 电脑上渲染，中文随便写
    b.oled.text("按 确认键 继续", y=36, size=14).show()
    b.led.on()
    b.speaker.play("小星星")                   # 旋律在固件里跑，电脑不用守着
    print(b.buttons.wait("ok", timeout=30))    # 等按键，返回键名；超时返回 None
    b.oled.image("photo.png").show()           # 图片自动缩放、抖动成黑白
```

没有板子时把 `Aimika_bridge()` 换成 `Aimika_bridge(simulate=True)`，其余代码一个字不用改。画完想先看效果：`b.oled.save("preview.png")`。

## 模拟器

`Aimika_bridge(simulate=True)` 用一个纯 Python 的"虚拟固件"代替串口：同一套协议代码，LED、OLED、声音、按键、马达、红外、传感器都有状态。它把串口换成了内存里的回环，因此无需硬件也能开发、测试和演示。

```python
b = Aimika_bridge(simulate=True).connect()
b.sim.press("ok"); b.sim.tap("up")            # 模拟按键
b.sim.ir_send(0x00, 0x45, realtime=True)      # 模拟遥控器发一帧 NEC
b.sim.frame                                   # 屏上现在的内容（1024 字节）
b.sim.sounding(); b.sim.sound_log             # 正在响什么；响过的记录
b.sim.env["temp_c"] = 30.0                    # 改"环境"：温度、湿度、加速度、光强……
```

命令行加 `--sim` 走同一套逻辑，例如 `aimika_bridge --sim oled text "你好 米卡" --snapshot a.png`。

## 功能 API

### 画面

```python
b.oled.text("第一行", 0, 0, size=16)       # x, y, 字高
b.oled.rect(0, 0, 127, 20, outline=1)
b.oled.line([(0, 30), (60, 40), (127, 30)])
b.oled.pixel(64, 32)
b.oled.draw.ellipse((90, 40, 120, 60), fill=255)   # 直接用 Pillow 的 ImageDraw
b.oled.show()                             # 只发变了的页；大改动自动发整帧
b.oled.clear().show()
b.oled.contrast(0x7F)                     # 0–255
b.oled.invert(True)
b.oled.off()
```

![OLED 显示效果（AI 语音演示）](https://raw.githubusercontent.com/HonestQiao/aimika_bridge-sdk/main/docs/oled_demo.png)

`show()` 之后画面留在屏上，程序退出也不会消失。115200 波特下整帧约 0.14 秒（约 7 帧/秒），要放动画可以用 `Aimika_bridge(baud=460800)`（约 14 帧/秒）。

### 声音

```python
b.buzzer.beep(1000, 200)                 # 蜂鸣器：30 Hz – 10 kHz
with b.buzzer.tone(440):                 # 一直响，离开 with 自动停
    ...
b.speaker.tone(880, 300)                 # 扬声器：490 Hz – 10 kHz，占空比封顶 10%
b.speaker.play("欢乐颂")                  # 自带：小星星、两只老虎、欢乐颂、生日歌
b.speaker.play("my:d=4,o=5,b=120:c,d,e,f,g,2", semitones=-2)   # 或者一段 RTTTL
b.speaker.play("ring.rtttl")             # 或者 .rtttl 文件
b.speaker.wait()                         # 等放完
b.speaker.stop()
b.buzzer.melody([(880, 100), (0, 50), (988, 100)])   # 直接给 [(频率, 毫秒)]，0 是休止
```

旋律由固件逐音符播放，电脑这边可以去做别的事。低于 490 Hz 的音放到扬声器时会自动抬高八度。

### 按键

```python
b.buttons.state()                # {"up": False, "down": False, "left": ..., "right": ..., "ok": ..., "an3": ...}
b.buttons.pressed()              # 此刻按着的键
b.buttons.events()               # 自上次读取以来发生过的 [("ok", "press"), ("ok", "release")]，很快的一下也不会漏
b.buttons.wait()                 # 等任意键按下，返回键名
b.buttons.wait(("left", "right"), timeout=10)
b.buttons.wait_release("ok")
```

五向键：`up` `down` `left` `right` `ok`；`an3` 是 AN3（RA1）扩展按键，普通输入，不会复位（硬件复位键是 AN1 / RE3/MCLR）。

**关于旋转编码器**：板上的 RB6/RB7 一对引脚被 USB 串口（MCP2221）和旋转编码器经 SW2 物理复用，二者不能同时占用。本 SDK 默认走 USB 模式（SW2 拨上位 UART），此时编码器不可用。要使用编码器，需让固件进入 J6 模式（按住 RA7 开机记住 ENC、按住 AN2 开机切回并记住 UART，不按键沿用记忆；SW2 仍须拨下位编码器），串口随之改走 J6 外接的 USB2TTL，连接时用 `--port` 指定该串口。SDK 目前未封装编码器读数，可直接发 `aimika_bridge raw ENC` 调用固件命令。两种模式的进入方式、接线与状态屏详见[固件仓库 README 的「串口与旋转编码器」](https://github.com/HonestQiao/aimika_bridge-firmware#串口与旋转编码器)（Gitee 镜像：<https://gitee.com/honestqiao/aimika_bridge-firmware>）。

### LED 与马达

```python
b.led.on(); b.led.off(); b.led.level(0.5); b.led.blink(500)   # blink：每 500ms 闪 50ms
b.motor.run(500)                  # 最多 2000ms，到点自动停
with b.motor.on(): ...            # 离开 with 自动停
```

### 传感器

```python
b.temperature(); b.humidity()     # SHT40：°C、%RH
b.tcn75.read()                    # 板上温度 °C
b.imu.read()                      # {"accel": {"x","y","z"} 单位 g，"gyro": {...} 单位 °/s}
b.imu.calibrate()                 # 板子静置时校陀螺零偏
b.imu.temperature()               # 芯片内部温度，只看相对变化
b.light.read()                    # RPR-0521RS：{"data0": 可见+红外, "data1": 红外, "prox": 接近}，原始计数
b.light.close()                   # 关掉测量（接近检测的红外 LED 不再打脉冲）
b.power.volts()                   # PAC1954：四路电源电压
b.rtc.now(); b.rtc.set()          # 板上时钟（有纽扣电池）；set() 不给参数就按电脑时间对时
b.eeprom.write(0, data); b.eeprom.read(0, len(data))   # 16KB，掉电保持
b.adc.read(0); b.adc.volts(0)     # 通道 0 = RA0（J1）、2 = RA2；原始 0–1023 / 电压
b.sensors()                       # 一口气读一遍，返回字典
```

厂家没有给光感的"计数 → 勒克斯"换算，所以只给原始值；比较亮暗用 `data0` 就够。

### 红外

```python
b.ir.wait(timeout=5)              # 遥控器按一下：返回 (地址, 命令)，超时 None（NEC 协议）
b.ir.capture(3)                   # 收 3 秒：[(地址, 命令, 是否重复码), ...]
```

SDK 的红外采集链路（`IRSTART`/`IRREAD` → 0.5µs 时间戳 → NEC 解码）。**采集总能收到边沿，但能否解出按键码取决于遥控器协议**。

**① 标准 NEC —— 解码成功**

- `b.ir.wait()` 返回 `(地址, 命令)`，重复码与连发帧行为符合 NEC 规范。

**② 私有协议遥控器 —— 能采集，NEC 不适用**

- 这类遥控器的脉冲格式与标准 NEC 不同：

| 参数 | 标准 NEC | 私有协议示例 |
| --- | --- | --- |
| 引导码 | 低 9000µs + 高 4500µs | 低 3048µs + 高 1566µs |
| 数据位低 | 560µs | 506µs |
| 位 0 高 | 560µs | 296µs |
| 位 1 高 | 1690µs | 1048µs |

- 这是脉冲距离编码的 NEC 变体，标准 `irdecode` 解不出，需用专用解码器。

**单位换算注意**：固件时间戳是 **0.5µs 分辨率**（原始计数），`irdecode.decode_edges()` 期望**微秒**。直接把 `IRREAD` 的原始计数喂给解码器会全部解不出——必须先 `t // 2`。`ir_live_assistant.py` 已按此处理。

### 状态和自检

```python
b.info                    # {"fw": "1.2.0", "proto": 1, "baud": 115200, "up_ms": ..., "devices": [...], "boot": "direct"}
b.reset_info()            # 这次为什么复位、上次运行了多久（POR/BOR/MCLR/WDT/…）
b.i2c_scan()              # 板上的 I2C 器件地址
b.ping_ms(50)             # 往返延迟
b.rx_counters()           # 串口收发出错计数
b.stop_all()              # 停掉所有声音、马达、闪灯
b.board.command("I2CTR 107 00 1")        # 直接发固件命令（地址等数值是十进制，数据是十六进制）
b.board.i2c_xfer(0x6B, b"\x00", 1)        # 任意 I2C 事务 → b"\x05"
b.board.sram_write(0, data); b.board.sram_read(0, len(data))   # 板上 128KB SRAM
```

`b.info["boot"]`：本次启动方式，`"bootloader"`（经引导块，主界面显示 `BL`）或 `"direct"`（直接启动）；旧固件无该字段时为 `None`。

## 命令行

每条命令都支持 `--json`，方便脚本和 AI 代理。全局选项 `--port --baud --sim --json` 写在子命令前后都行。

| 命令 | 作用 |
| --- | --- |
| `aimika_bridge doctor` | 自检；全通过返回 0，否则返回 1 |
| `aimika_bridge info` | 固件版本、启动模式、运行时间、器件、复位原因 |
| `aimika_bridge ping [-n 50]` | 往返延迟 |
| `aimika_bridge led on\|off\|blink [ms]\|<0-100>` | LED |
| `aimika_bridge oled text 你好 [--x N --y N --size N] [--snapshot a.png]` | 显示文字 |
| `aimika_bridge oled image 图片.png [--no-dither] [--x --y --width --height]` | 显示图片 |
| `aimika_bridge oled clear \| fill \| contrast <0-255> \| invert \| on \| off` | |
| `aimika_bridge beep [Hz] [ms] [--dev speaker\|buzzer] [--wait]` | 响一声 |
| `aimika_bridge play 小星星 [--dev speaker] [--wait] [--key N]` | 放曲子：歌名 / RTTTL / .rtttl 文件 |
| `aimika_bridge songs` | 列出自带的曲子 |
| `aimika_bridge keys` / `aimika_bridge keys wait [名字] [--timeout 秒] [--release]` | 按键 |
| `aimika_bridge motor [ms]` / `aimika_bridge motor 0` | 马达 |
| `aimika_bridge ir [--timeout 5]` | 收红外 |
| `aimika_bridge sensors` | 温湿度、板温、加速度、陀螺、电源电压、时钟、ADC |
| `aimika_bridge light [--keep-on]` / `aimika_bridge light --off` | 光感、接近检测 |
| `aimika_bridge rtc` / `aimika_bridge rtc --set` | 板上时钟 / 按电脑时间对时 |
| `aimika_bridge raw HELLO` | 直接发固件命令 |

```bash
aimika_bridge --sim oled text "你好 米卡" --snapshot a.png    # 没有板子：渲染出来存成图片
aimika_bridge --json info
aimika_bridge oled text "温度 23.5°C" && aimika_bridge beep
AIMIKA_BRIDGE_PORT=你的串口名 aimika_bridge info            # 插了多块板子时指定
```

## 功能示例

每项功能一个可直接运行的脚本，都支持 `--sim`（模拟器，不碰硬件）与 `--port <串口>`（真板实测）：

| 脚本 | 功能 | 脚本 | 功能 |
| --- | --- | --- | --- |
| `led.py` | LED 亮度/闪烁 | `oled_text.py` | OLED 文字 |
| `oled_graphics.py` | OLED 图形 | `buttons.py` | 按键读取/等待 |
| `buzzer.py` | 蜂鸣器 | `speaker.py` | 扬声器与内置曲目 |
| `motor.py` | 马达震动 | `temp_humidity.py` | SHT40 温湿度 |
| `board_temp.py` | 板温与光照 | `imu.py` | 加速度/陀螺 |
| `power.py` | 电源电压 | `rtc.py` | 板载时钟 |
| `eeprom.py` | EEPROM 读写 | `ir.py` | 红外接收 |
| `board_status.py` | 开机状态/串口模式 | `nl_control.py` | 自然语言控制 |

```bash
python examples/led.py --sim                          # 先仿真
python examples/led.py --port /dev/cu.usbmodem142101  # 真板实测；Windows 端口形如 COM3
```
（以上在已激活 `.venv` 的终端中执行；不激活时 macOS/Linux 用 `.venv/bin/python`，Windows 用 `.venv\Scripts\python.exe`。）

## 固件协议

**当前版本：aimika_bridge v1.2.0，协议 1**

一行一条命令（≤95 字符，`\n` 结尾，不分大小写），一行应答 `OK …` 或 `ERR <码> …`。数值参数一律十进制。
命令里带 `*<n>` 时，换行后跟 n 个原始字节（载荷），固件收满回 `OK`。

| 命令 | 应答 | 说明 |
| --- | --- | --- |
| `PING` / `HELLO` | `OK PONG <ms>` / `OK AIMIKA_BRIDGE fw= proto= baud= up= dev= mode= boot=` | 握手；dev 是上电扫到的器件，mode=USB\|J6，boot=BOOTLOADER\|DIRECT |
| `RSTINFO` | `OK boots= pcon= cause=… prev=…` | 复位取证 |
| `BAUD <rate>` / `RESET` / `ECHO <text>` / `RXCOUNT` | | 9600–460800；上电 115200 |
| `LED <0-1023>` / `BLINK <ms>` | | 0 最亮；每周期亮 50ms |
| `KEYS` | `OK cur=<hex> press=<hex> rel=<hex>` | 位：up down left right ok an3；press/rel 读走即清 |
| `OLEDINIT` / `OLEDPAGE <p> *128` / `OLEDFRAME *1024` | `OK` / `ERR 6` | 页格式：8 页 × 128 列，低位在上 |
| `OLEDCLR` / `OLEDON` / `OLEDOFF` / `OLEDCON <0-255>` / `OLEDINV <0\|1>` | `OK` | |
| `TONE <dev> <hz> <ms> [duty]` / `TONE 0` / `TONE <dev> 0` | `OK` | dev 1 蜂鸣器 30–10kHz，2 扬声器 490–10kHz（占空比 ≤10%）；ms=0 一直响 |
| `MELODY <dev> *<4n>` / `MELODY` | `OK` / `OK done= pos= total=` | 音符表：uint16 频率 + uint16 毫秒，小端；0 为休止；最多 256 个 |
| `TONEM <dev>` | `OK <hz> n= tt=` | 固件自测频率 |
| `MOTOR <ms>` | `OK` | 最多 2000ms |
| `IRSTART` / `IRREAD` | `OK` / `OK <t32>/<电平>,… drop=<n>` | NEC 边沿；t32 单位 0.5µs |
| `I2CSCAN` / `I2CTR <addr> <wlen> <rlen> <hex…>` / `ADC <ch>` / `PINS` | | |
| `SRAMW <addr> *<n>` / `SRAMR <addr> <n>` / `SRAMTEST` | `OK` / 原样 n 字节 | 0x400–0x7FF 帧缓冲、0x1000–0x13FF 音符表，别占 |

错误码：1 未知命令｜2 参数错｜3 器件/总线错｜4 校验不符｜5 载荷超时｜6 OLED 写失败｜7 串口出错已重同步｜9 蜂鸣器在响无法测扬声器。

固件上有看门狗（约 2 秒）：主循环卡死会自动复位，复位后所有输出是关的；`RSTINFO` 里能看到 `WDT`。

## AI 编程

三者共用 SDK 核心（`Aimika_bridge` 统一接口），不重复实现协议或业务逻辑。

### MCP 服务器

把板子能力暴露为 38 个 MCP 工具，与 CLI 能力一一对应，stdio 传输：

| 分组 | 工具 |
| --- | --- |
| 状态与自检 | `board_info`、`doctor`、`ping`、`rx_counters`、`board_reset` |
| 传感器、时钟与总线 | `read_sensors`、`temperature_humidity`、`read_light`、`light_close`、`imu_calibrate`、`power_detail`、`adc_read`、`rtc_now`、`rtc_set`、`eeprom_read`、`eeprom_write`、`i2c_scan`、`i2c_transfer` |
| OLED 显示 | `oled_text`、`oled_image`、`oled_clear`、`oled_contrast`、`oled_invert`、`oled_display`、`show_env_panel`、`show_temperature_humidity` |
| LED、声音与马达 | `led`、`set_led`、`beep`、`play_song`、`motor_run`、`stop_all` |
| 输入 | `read_buttons`、`buttons_wait`、`buttons_events`、`read_ir` |
| 其他 | `raw_command`、`list_songs` |

安装依赖（mcp 是可选依赖，核心 SDK 不受影响；在已激活 `.venv` 的 SDK 源码目录执行）：
```bash
pip install -e ".[mcp]"
```

取得本机 `aimika_bridge-mcp` 路径：macOS/Linux 执行 `which aimika_bridge-mcp`；Windows PowerShell 执行 `(Get-Command aimika_bridge-mcp).Source` 或 `where aimika_bridge-mcp`。

MCP 客户端配置（`mcpServers`）——**macOS / Linux**：
```json
{"aimika_bridge": {"command": "/你的路径/aimika_bridge-sdk/.venv/bin/aimika_bridge-mcp"}}
```

**Windows**（JSON 中反斜杠须写成 `\\`，或用正斜杠 `/`）：
```json
{"aimika_bridge": {"command": "C:\\Users\\你的用户名\\aimika_bridge-sdk\\.venv\\Scripts\\aimika_bridge-mcp.exe"}}
```
无板子演示：启动时加环境变量 `AIMIKA_BRIDGE_SIM=1`。

自带客户端验证脚本（列工具 + 逐个调用，默认模拟器；在激活的虚拟环境中执行）：
```bash
python tools/verify_mcp.py            # 模拟器：32/32 通过（31 个只读/显示工具，32 次调用）
python tools/verify_mcp.py --real     # 真板：32/32 通过
```

MCP 服务器首次调用工具时连接串口并保持占用；期间同一块板子不能再被 CLI 或其他程序打开。

### Skill

Skill `aimika-bridge-sensor-display`：智能体加载后，可自动完成环境安装（内部执行 `skill/scripts/install_env.py`，用户无需手敲命令），并覆盖全部 38 个板子能力。核心默认动作是"读温度、湿度、亮度并用中文显示到 OLED"（走 `show_env_panel`），LED、声音、按键、红外、时钟、EEPROM、I2C/ADC 等板子操作同样一句话驱动。Skill 与 MCP 解耦：有 MCP 时走 MCP 工具，没有 MCP 时由 `skill/scripts/board_cli.py` 提供完全对等的 38 项能力；每次操作前用 `--probe` 探测串口独占状态，避免与常驻 MCP 抢口。可安装地址：<https://raw.githubusercontent.com/HonestQiao/aimika_bridge-sdk/main/skill/SKILL.md>（Gitee 镜像：<https://gitee.com/honestqiao/aimika_bridge-sdk/raw/main/skill/SKILL.md>）。

### 演示

```bash
# 自然语言操控：中文 → 意图 → SDK 动作（在已激活 .venv 的终端中执行）
python examples/nl_control.py "把温湿度显示到屏幕上"
```

自然语言解析是离线规则版，输出意图 JSON；接真实 LLM 时把 `parse_intent()` 换成模型输出同结构 JSON 即可，执行层不动。

## 测试

```bash
cd tests && python -m unittest discover -s . -p "test_*.py"   # Windows 用 python；macOS/Linux 亦可用 python3
```

共 129 个单元测试，不需要硬件；`live_test.py` 是对真板子的回归，板子连着时手动跑。

IMU 连续采集验证（要连板子）：

```bash
python tools/imu_stream_test.py --hz 100 --seconds 10   # macOS/Linux 亦可用 python3
```

单调时钟调度到目标频率，统计实际频率、采样点数、间隔抖动、串口错误与数据有效性。频率上限受电脑轮询 I²C 的速度限制。

真板实测脚本位于 `tests/hardware/`，连接硬件时可手动运行。

## 遇到问题

| 现象 | 处理 |
| --- | --- |
| `串口 … 正被别的程序占用` | 同一时刻只能有一个程序连板子。MCP 服务器在首次调用工具后会保持串口连接，切到 CLI 前先停止 MCP 客户端；也检查 MPLAB 串口窗口、串口助手等其他进程 |
| `没有找到 AI 米卡` | 查 USB 线（要能传数据的）、板子电源开关、SW2 拨在上位 UART；或 `Aimika_bridge(port=...)` 指定 |
| `板子没有应答` | 固件不是 aimika_bridge？用 [固件仓库](https://github.com/HonestQiao/aimika_bridge-firmware)（Gitee 镜像：<https://gitee.com/honestqiao/aimika_bridge-firmware>）的 hex 重烧；按一下复位键 |
| `固件……要协议 1` | 同上，固件版本太旧 |
| 命令偶发超时 | 拔插 USB；`aimika_bridge doctor` 看延迟。SDK 每条命令都有超时和一次自动重试 |
| 遥控器按键 `b.ir.wait()` 一直超时、但边沿数在涨 | 多半不是标准 NEC 协议（如空调遥控器）。见[功能 API → 红外](#红外)——采集正常不等于能解出按键码 |

## 相关链接

### aimika-bootloader 仓库

- GitHub：<https://github.com/HonestQiao/aimika-bootloader>
- Gitee：<https://gitee.com/honestqiao/aimika-bootloader>
- 说明：通用引导块 v1.0.0（`aimika_bootloader_v1.0.0.hex`，SNAP 首次烧录，之后可经 Type-C 串口更新应用）

### aimika_bridge-firmware 仓库

- GitHub：<https://github.com/HonestQiao/aimika_bridge-firmware>
- Gitee：<https://gitee.com/honestqiao/aimika_bridge-firmware>
- 说明：固件 v1.2.0，协议 1；含 SNAP 版 `aimika_bridge_v1.2.0.hex` 与串口版 `aimika_bridge_v1.2.0_app.hex`

### aimika_bridge-sdk 仓库（本仓库）

- GitHub：<https://github.com/HonestQiao/aimika_bridge-sdk>
- Gitee：<https://gitee.com/honestqiao/aimika_bridge-sdk>
- 说明：Python SDK 与命令行工具，当前版本 1.2.0（含 MCP 服务器与 Skill）

### aimika_bridge-docs 仓库

- GitHub：<https://github.com/HonestQiao/aimika_bridge-docs>
- Gitee：<https://gitee.com/honestqiao/aimika_bridge-docs>
- 说明：19 篇使用文档与配套示例代码，入口 `README.md`，重点看 `02-flashing.md`、`03-cli.md`、`04-sdk-quickstart.md`

### aimika-flasher 仓库

- GitHub：<https://github.com/HonestQiao/aimika-flasher>
- Gitee：<https://gitee.com/honestqiao/aimika-flasher>
- 说明：Electron 图形化烧录工具 v1.0.0，支持 Windows / macOS / Linux，兼容 MPLAB SNAP 与 Type-C 串口烧录

### 其他资料

- 实践分享帖：<https://forum.eepw.com.cn/thread/402951/1>
