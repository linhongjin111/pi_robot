# 2026-06-05 打包更新说明

本文档说明本次重新打包相对于上一份交接包 `/home/linalk/pi-voice-terminal-handover-20260602.zip` 的主要更新内容。上一份交接包生成时间为 2026-06-02 16:51 左右，大小约 434K。本次更新的核心是给桌面专注陪伴机器人增加 I2C OLED 表情屏能力，让机器人除了语音、RGB 灯和舵机动作之外，也能通过“小脸”表达倾听、思考、说话、开心、惊讶等状态。

## 1. 总体变化

相对 20260602 版本，本次主要新增：

- 新增 `expression_display_node`，作为独立 ROS2 节点驱动 OLED 表情屏。
- 新增 SSD1306 I2C 128x64 单色 OLED 渲染适配器。
- 新增表情状态机 `FaceExpressionRuntime`，自动根据助手状态、播放状态、唤醒事件和工具执行结果切换表情。
- 新增 `/assistant/display_command` 命令通道。
- 新增 `set_face_expression` 工具能力，并通过 MCP 暴露为 `self.face.set_expression`。
- 新增 `FaceDisplayCommandAdapter`，让 Tool Hub 可以发布表情显示命令。
- 默认运行拓扑加入 `expression_display_node`。
- Docker/Compose/依赖配置加入 I2C OLED 支持。
- 新增 systemd 服务文件，用于把 Docker Compose 栈注册成系统服务。
- 新增 OLED 表情相关单元测试。

## 2. 新增文件

相对上一份 20260602 压缩包，本次新增的关键文件包括：

- `docs/package-update-20260605.md`：本次更新说明。
- `docs/business-change-logs/20260604-212940__i2c-oled-face-expression-display.md`
- `docs/business-change-logs/20260604-222152__oled-listening-expression-recovery.md`
- `docs/business-change-logs/20260604-223442__oled-listening-expression-cute-style.md`
- `deploy/systemd/pi-voice-terminal.service`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/display_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/face_display_command_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/face_expression.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/expression_display_node.py`
- `tests/test_expression_display.py`

## 3. OLED 表情屏能力

### 3.1 新增表情节点

新增节点：

```text
expression_display_node
```

该节点订阅以下事件：

- `/assistant/state`
- `/assistant/playback_state`
- `/assistant/wake_event`
- `/assistant/action_result`
- `/assistant/display_command`

它会根据当前系统状态自动渲染机器人表情：

- `IDLE`：neutral 中性表情；
- `LISTENING`：listening 倾听表情；
- `ENDPOINTING / ASR_RUNNING / THINKING`：thinking 思考表情；
- `SPEAKING` 或播放中：speaking 说话表情；
- 唤醒事件：短暂 surprised 惊讶表情；
- 工具执行成功：短暂 happy 开心表情；
- 工具执行失败或播放失败：error 错误表情。

### 3.2 支持的表情

当前支持的标准表情：

```text
neutral
listening
thinking
speaking
happy
sad
surprised
error
```

同时支持部分中英文别名，例如：

- `开心` / `高兴` -> `happy`
- `伤心` / `难过` -> `sad`
- `思考` -> `thinking`
- `说话` -> `speaking`
- `聆听` / `听` -> `listening`
- `惊讶` -> `surprised`
- `错误` -> `error`

### 3.3 倾听表情优化

本次还对 listening 表情做了风格调整：

- 从“睁大眼 + 声波线”的功能型表情，改为更可爱的期待表情；
- 使用圆润眼睛、轻微眼睛上下浮动、脸颊和小嘴；
- 保留动画帧变化，避免屏幕静态无反馈。

这更符合“桌面监督专注情感陪伴机器人”的人格展示。

## 4. set_face_expression 工具

本次新增 Tool Hub 能力：

```text
set_face_expression
```

MCP 工具名：

```text
self.face.set_expression
```

参数：

```text
expression: neutral | listening | thinking | speaking | happy | sad | surprised | error
duration_ms: 200-10000，默认 2000
```

用途：

- LLM 可以根据对话语义临时显示开心、伤心、惊讶、思考等表情；
- 表情工具只是短暂覆盖，时间结束后会自动回到助手当前状态对应的基础表情；
- 常规倾听、思考、说话表情仍由系统自动控制，不需要 LLM 手动触发。

技术链路：

```text
LLM / MCP / 本地动作
-> ToolCallEnvelope(set_face_expression)
-> tool_hub_node
-> FaceDisplayCommandAdapter
-> /assistant/display_command
-> expression_display_node
-> SSD1306 OLED
```

## 5. 硬件和配置变化

### 5.1 新增 I2C OLED 配置

`.env.example` 和 `compose.yaml` 新增：

```text
ASSISTANT_FACE_DISPLAY_ENABLED=true
ASSISTANT_FACE_DISPLAY_DRIVER=ssd1306
ASSISTANT_FACE_DISPLAY_I2C_BUS=1
ASSISTANT_FACE_DISPLAY_I2C_ADDRESS=0x3c
ASSISTANT_FACE_DISPLAY_WIDTH=128
ASSISTANT_FACE_DISPLAY_HEIGHT=64
ASSISTANT_FACE_DISPLAY_BRIGHTNESS=64
ASSISTANT_FACE_DISPLAY_FPS=12
```

默认面向常见 128x64 SSD1306 I2C OLED，地址为 `0x3c`，I2C bus 为 `1`。

### 5.2 Compose 设备映射

`compose.yaml` 新增：

```text
/dev/i2c-1:/dev/i2c-1
```

这让容器内的 `expression_display_node` 可以访问树莓派 I2C 总线。

### 5.3 新增依赖

Python 和容器依赖新增：

- `smbus2`
- `i2c-tools`

涉及文件：

- `pyproject.toml`
- `uv.lock`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `docker/ros2_app/Dockerfile`

## 6. 默认运行拓扑变化

`runtime_topology.py` 新增默认节点：

```text
expression_display_node
```

因此通过默认 launch 启动时，OLED 表情节点会和语音、LLM、Tool Hub、TTS、视觉跟踪等节点一起启动。

如果没有接 OLED 或 I2C 不可用，节点会回退到 `NullFaceDisplayAdapter`，不会阻塞主语音链路。

## 7. systemd 部署文件

新增文件：

```text
deploy/systemd/pi-voice-terminal.service
```

用途：

- 将 `docker compose up -d --no-build --remove-orphans ros2_app whisper_local piper_local` 注册为 systemd 服务；
- 便于树莓派开机后自动启动主应用；
- `ExecStop` 使用 `docker compose stop` 停止服务；
- 服务依赖 `docker.service` 和网络在线。

注意：该 service 的 `WorkingDirectory` 写的是当前机器路径：

```text
/home/linalk/pi-voice-terminal
```

交接到其他机器时，需要按实际目录修改。

## 8. 测试覆盖

新增测试文件：

```text
tests/test_expression_display.py
```

新增或补充的测试覆盖：

- 表情状态机会根据助手状态切换；
- 播放完成后恢复当前 assistant state 对应表情；
- 唤醒惊讶表情只是短暂覆盖，不会永久盖住 listening；
- 手动 override 到期后恢复基础表情；
- 中文/英文表情别名归一化；
- SSD1306 渲染 buffer 尺寸正确；
- listening 表情和 neutral 不同，并且有动画变化；
- Tool Hub 可以执行 `set_face_expression` 并发布 `DisplayCommandEnvelope`；
- MCP 工具列表包含 `self.face.set_expression`；
- 默认运行拓扑包含 `expression_display_node`。

## 9. 对 PPT 交接的表达建议

这次更新适合在 PPT 中概括为：

> 相比上一版，本次版本为桌面机器人增加了 OLED 表情屏，使机器人从“会听、会说、会动”升级为“会看起来有情绪反馈”的陪伴终端。

建议展示点：

1. 多模态反馈升级：语音 + RGB 灯 + 舵机 + OLED 表情。
2. 状态可视化：倾听、思考、说话、惊讶、开心、错误都能在屏幕上显示。
3. 情感陪伴增强：普通对话时可通过表情增强亲和力。
4. 工具能力扩展：LLM 可以调用 `set_face_expression` 临时显示语义表情。
5. 工程可扩展：OLED 显示作为独立 ROS2 节点，不影响主语音链路。

## 10. 本次压缩包说明

本次重新打包仍采用交接源码包策略，排除以下内容：

- `.git/`
- `.venv/`
- `logs/`
- `models/`
- `state/`
- `.env`
- pytest/ruff 缓存
- ROS2 build/install/log 产物
- core dump

因此压缩包适合发送给他人阅读源码、文档、测试和制作 PPT。如果要实机运行 OLED，需要确认：

- 树莓派已启用 I2C；
- OLED 接到 I2C bus 1；
- 设备地址是 `0x3c`，否则修改 `ASSISTANT_FACE_DISPLAY_I2C_ADDRESS`；
- 容器能访问 `/dev/i2c-1`；
- 已重新构建包含 `smbus2` 和 `i2c-tools` 的 `ros2_app` 镜像。

