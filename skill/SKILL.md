---
name: aimika-bridge-sensor-display
description: |
  控制威芯米 AI 米卡（aimika_bridge）开发板：读温度、湿度、亮度并用中文三行显示到 OLED；也可按用户要求控制 OLED 文字与图片、LED、蜂鸣与旋律、马达、按键与红外、时钟、EEPROM、I2C/ADC 与板子自检复位。当用户说"读温湿度并显示""把温度显示到屏幕上""读温度湿度亮度用中文显示""让米卡亮灯/播放/读按键/显示图片""sensor display"等，或任何涉及 AI 米卡板子操作时使用本技能。通过 aimika_bridge SDK/MCP 驱动真实硬件；与板子无关的通用问题不使用本技能。
agent_created: true
allowed-tools: Read, Write, Bash, mcp__aimika_bridge__board_info, mcp__aimika_bridge__doctor, mcp__aimika_bridge__ping, mcp__aimika_bridge__rx_counters, mcp__aimika_bridge__board_reset, mcp__aimika_bridge__read_sensors, mcp__aimika_bridge__temperature_humidity, mcp__aimika_bridge__read_light, mcp__aimika_bridge__light_close, mcp__aimika_bridge__imu_calibrate, mcp__aimika_bridge__power_detail, mcp__aimika_bridge__adc_read, mcp__aimika_bridge__rtc_now, mcp__aimika_bridge__rtc_set, mcp__aimika_bridge__eeprom_read, mcp__aimika_bridge__eeprom_write, mcp__aimika_bridge__i2c_scan, mcp__aimika_bridge__i2c_transfer, mcp__aimika_bridge__oled_text, mcp__aimika_bridge__oled_image, mcp__aimika_bridge__oled_contrast, mcp__aimika_bridge__oled_invert, mcp__aimika_bridge__oled_display, mcp__aimika_bridge__oled_clear, mcp__aimika_bridge__show_env_panel, mcp__aimika_bridge__show_temperature_humidity, mcp__aimika_bridge__led, mcp__aimika_bridge__set_led, mcp__aimika_bridge__beep, mcp__aimika_bridge__play_song, mcp__aimika_bridge__motor_run, mcp__aimika_bridge__stop_all, mcp__aimika_bridge__read_buttons, mcp__aimika_bridge__buttons_wait, mcp__aimika_bridge__buttons_events, mcp__aimika_bridge__read_ir, mcp__aimika_bridge__raw_command, mcp__aimika_bridge__list_songs
---

# AI 米卡 · 读传感器并中文显示到 OLED

让智能体独立完成「自动准备环境 → 按用户的话控制板子 → 回报结果」，无需用户逐步指导。MCP 提供的 38 个能力本 Skill 全部可用；核心默认动作是读温度、湿度、亮度并用中文三行显示到 OLED，与 CLI、SDK 共用同一套核心。

## 自动安装环境（首次使用必须先做）

执行本技能目录下的 `scripts/install_env.py`，自动完成 SDK 克隆、虚拟环境、依赖安装、MCP 配置写入与自检（幂等，可重复执行）：

```bash
python scripts/install_env.py              # 相对本技能目录；默认装到当前目录的 aimika_bridge-sdk
python scripts/install_env.py --check      # 只检查，不改动
python scripts/install_env.py --dir /path/to/aimika_bridge-sdk
python scripts/install_env.py --no-mcp     # 不写 MCP 配置，只用 CLI 路径
```

脚本依次完成：克隆 SDK（GitHub 主源，失败自动切 Gitee 镜像）→ 创建 `.venv` → `pip install -e ".[mcp]"` → 取得 `aimika_bridge-mcp` 绝对路径并合并写入 `~/.workbuddy/mcp.json` 的 `mcpServers.aimika_bridge`（`--no-mcp` 时跳过此步）→ 以 `AIMIKA_BRIDGE_SIM=1` 运行 `tools/verify_mcp.py` 自检。

脚本执行后，若客户端尚未信任该 MCP 服务器，提示用户在连接器管理页点「信任」；若调用报工具权限不足，提示放行 `mcp__aimika_bridge` 后重启客户端。这两步属于客户端交互，不能由脚本代劳。

无板子演示：启动 MCP 服务器时加环境变量 `AIMIKA_BRIDGE_SIM=1`，读数为模拟值，回报时须说明。

## 能力总览（与 MCP 38 个工具一一对应）

用户说人话即可，工具选择、参数填写与调用顺序全部由智能体完成：

| 用户想做的事 | 可用能力 |
| --- | --- |
| 确认在线、固件版本、器件、自检与延迟、复位 | `board_info`、`doctor`、`ping`、`rx_counters`、`board_reset` |
| 读温度、湿度、亮度、全部传感器、IMU 校准、功耗、ADC | `show_env_panel`、`temperature_humidity`、`read_sensors`、`read_light`、`light_close`、`imu_calibrate`、`power_detail`、`adc_read` |
| OLED 中文三行显示、自定义文字、图片、对比度、反色、开关、清屏 | `show_env_panel`、`show_temperature_humidity`、`oled_text`、`oled_image`、`oled_contrast`、`oled_invert`、`oled_display`、`oled_clear` |
| LED 开关/闪烁/亮度、蜂鸣、旋律播放与移调、马达、一键停止 | `led`、`set_led`、`beep`、`play_song`、`motor_run`、`stop_all`、`list_songs` |
| 读按键、等待按键、按键事件、红外采集解码 | `read_buttons`、`buttons_wait`、`buttons_events`、`read_ir` |
| 时钟读写、EEPROM 读写、I2C 扫描与传输、原始命令 | `rtc_now`、`rtc_set`、`eeprom_read`、`eeprom_write`、`i2c_scan`、`i2c_transfer`、`raw_command` |

## 执行（自动探测，MCP 与 CLI 对等可切换）

Skill 本身只是一份指令，不占串口。真正占用串口的是 MCP 服务器进程（首次调用后常驻，直到客户端退出）或 CLI 脚本（短连接，用完即释放）。两条路径覆盖完全相同的 38 个能力，参数与返回 JSON 也一致，用户可以随时停用 MCP 而 Skill 仍稳定运行。

每次操作板子前先探测一次（只读，不碰板子）：

```bash
python scripts/board_cli.py --probe
```

返回 `recommendation`：`mcp`（MCP 进程在运行）→ 用 MCP 工具；`mcp_or_busy`（串口已被独占）→ 优先调 MCP 工具，若 MCP 不可用则提示用户关闭占口程序，**不要启动 CLI**；`cli`（MCP 未运行且串口空闲）→ 直接走下方 CLI 路径。

按探测结果选择，用户无需判断，也不要在同一次任务里混用两条路径：

1. `recommendation` 为 `mcp` 或 `mcp_or_busy` 时，用 MCP 工具；若工具不存在、未信任、权限未放行或调用失败，先按 `mcp_or_busy` 处理，提示用户点「信任 / 放行权限」并重启客户端，或关闭占口的程序。
2. `recommendation` 为 `cli` 时，直接走下方 CLI 路径，不必尝试 MCP。

两条路径共用的执行步骤（工具名与参数见 18 篇及上表）：

1. 调用 `board_info` 确认板子在线、固件版本、是否模拟器（同时返回 I2C 器件列表）。
2. 当用户要求读温度、湿度、亮度并上屏时，调用 `show_env_panel`：一步完成「读 SHT40 温湿度 + RPR-0521RS 光照 + 中文三行显示到 OLED（温度/湿度/亮度）」，返回 `{temp_c, humidity, light, shown_on_oled}`；内部读完自动关闭光感测量。
3. 用户提出其他要求（亮灯、显示图片、播放旋律、读按键、读时钟、I2C 操作等）时，按上表直接选用对应能力，不必让用户指定工具名或参数。
4. 按下方回报格式用中文回报用户。若 `shown_on_oled` 不为 true，报告异常。

回报格式：`温度 X C / 湿度 Y % / 亮度 Z，已中文显示到 OLED`（示例：`温度 18.7 C / 湿度 48.4 % / 亮度 130，已中文显示到 OLED`）。

## CLI 路径（无 MCP 时，38 项能力对等）

用 `scripts/board_cli.py`，工具名与 18 篇的 38 个 MCP 工具完全一致，入参为 JSON 对象，返回同样的 JSON 文本；每次调用短连接，用完即释放串口：

```bash
python scripts/board_cli.py show_env_panel
python scripts/board_cli.py oled_text --args '{"text":"你好","size":16}'
python scripts/board_cli.py --sim board_info    # 模拟器，不碰硬件
python scripts/board_cli.py --list              # 列出全部 38 个工具名
```

`scripts/show_env_panel.py` 是核心面板的简写脚本，与 `board_cli.py show_env_panel` 等价。

## 验证标准

- 智能体无需用户逐步指导即可完成：准备环境 → 判断板子在线 → 理解用户意图并选用合适能力 → 中文回报结果。
- 环境显示场景的回报含具体数值与「已中文显示到 OLED」确认；模拟器模式须明确说明是模拟读数。
- 不主动触发发声、震动，不改写 EEPROM、时钟或复位板子；仅当用户明确提出相应要求时才执行这些操作。
- 无 MCP 时，38 项能力通过 `board_cli.py` 对等可用；每次操作前用 `--probe` 确认串口状态，不与常驻 MCP 抢口。

## 相关资源

- SDK 仓库：<https://github.com/HonestQiao/aimika_bridge-sdk>（镜像：<https://gitee.com/honestqiao/aimika_bridge-sdk>）
- 文档与教程：<https://github.com/HonestQiao/aimika_bridge-docs>
- 本技能安装地址（随 SDK 仓发布）：<https://raw.githubusercontent.com/HonestQiao/aimika_bridge-sdk/main/skill/SKILL.md>
