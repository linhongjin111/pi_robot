# 2026-06-05 专注得分同步打包更新说明

本文档说明本次重新打包相对于上一份交接包 `/home/linalk/pi-voice-terminal-handover-20260605.zip` 的主要更新内容。本次更新重点是“专注得分”闭环：树莓派端完成或停止一次专注任务后，不再只在本地记录评分，而是可以把已计算好的专注分数和统计字段同步到 FlowMate Web 后端，供 Web 端专注分析图表使用。

## 1. 总体变化

本次主要新增：

- 专注结束事件 `FocusEventEnvelope` 增加最终得分和统计字段。
- `focus_guardian_node` 在专注完成或停止时，把 `FocusSessionStats` 写入 `finished/stopped` 事件。
- 新增 `flowmate_sync_node`，订阅 `/assistant/focus_event`，将专注得分同步到 FlowMate。
- 新增 FlowMate 同步配置，默认关闭，避免未配置环境时误上传。
- 新增本地 JSONL 失败队列，网络或接口异常时先落盘，后续定时重试。
- 运行拓扑支持按 `FLOWMATE_SYNC_ENABLED` 动态启用或跳过 `flowmate_sync_node`。
- 新增 FlowMate 接入说明文档和同步节点测试。
- 附带更新了人脸跟踪稳定性和 OLED 自定义表情能力。

## 2. 新增文件

相对上一份 20260605 压缩包，本次新增的关键文件包括：

- `docs/package-update-20260605-focus-score.md`：本次更新说明。
- `docs/pi-flowmate-focus-sync-handoff.md`：FlowMate Web 端接口和树莓派接入说明。
- `docs/business-change-logs/20260605-095019__focus-face-vision-tracking-optimization.md`
- `docs/business-change-logs/20260605-095444__llm-custom-oled-face-expression.md`
- `docs/business-change-logs/20260605-123702__flowmate-focus-session-sync.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/flowmate_sync_node.py`
- `tests/test_flowmate_sync_node.py`

## 3. 专注得分事件扩展

### 3.1 旧行为

上一版中，专注任务结束后：

- `focus_guardian_node` 会本地计算 `FocusSessionStats`；
- 写入 `logs/focus_sessions.jsonl`；
- 通过语音播报目标时长、有效专注、离座次数、状态不稳次数和专注评分；
- 发布普通 `finished/stopped` 事件，但事件里没有完整结构化评分字段。

因此外部 Web 系统如果要获取树莓派端评分，只能解析中文 summary 或另行读取本地日志，不适合稳定集成。

### 3.2 新行为

本次扩展 `FocusEventEnvelope`，在 `finished/stopped` 事件中携带结构化最终统计：

```text
score
started_at_ms
ended_at_ms
target_minutes
effective_seconds
away_count
unstable_count
phone_missing_count
```

`focus_guardian_node._finish_session()` 中拿到 `stats = self._session.stop(now_ms())` 后，会把 `stats` 填入最终事件：

```text
event_type = finished 或 stopped
score = stats.score
started_at_ms = stats.started_at_ms
ended_at_ms = stats.ended_at_ms
target_minutes = stats.target_minutes
effective_seconds = stats.effective_seconds
away_count = stats.away_count
unstable_count = stats.unstable_count
phone_missing_count = stats.phone_missing_count
```

这样同步节点可以直接消费 JSON 字段，不需要解析自然语言。

## 4. FlowMate 同步节点

新增节点：

```text
flowmate_sync_node
```

核心职责：

1. 订阅 `/assistant/focus_event`。
2. 只处理 `event_type in {"finished", "stopped"}`。
3. 要求事件必须有 `focus_session_id` 和 `score`。
4. 将树莓派字段映射成 FlowMate 设备接口请求体。
5. 调用 FlowMate 后端：

```http
POST /api/device/focus-sessions
X-Device-Token: <FLOWMATE_DEVICE_TOKEN>
Content-Type: application/json
```

### 4.1 字段映射

| 树莓派字段 | FlowMate 字段 |
| --- | --- |
| `FLOWMATE_DEVICE_ID` | `deviceId` |
| `FLOWMATE_USER_ID` | `userId` |
| `focus_session_id` | `focusSessionId` |
| `score` | `score` |
| `started_at_ms` | `startedAt` |
| `ended_at_ms` 或 `created_at_ms` | `endedAt` |
| `effective_seconds` | `effectiveSeconds` |
| `target_minutes` | `targetMinutes` |
| `away_count` | `awayCount` |
| `unstable_count` | `unstableCount` |
| `phone_missing_count` | `phoneMissingCount` |

时间戳会从毫秒转换为 ISO 字符串，例如：

```text
1970-01-01T00:00:01+00:00
```

### 4.2 上传接口

FlowMate 后端接口：

```text
POST {FLOWMATE_BASE_URL}/api/device/focus-sessions
```

认证头：

```text
X-Device-Token: {FLOWMATE_DEVICE_TOKEN}
```

Web 端使用 `deviceId + focusSessionId` 做幂等去重，因此树莓派端重复重试是安全的。

## 5. 失败队列和重试

新增 `JsonlRetryQueue`：

- 上传失败时，将 payload 追加到本地 JSONL 队列；
- 默认路径：

```text
${ASSISTANT_LOG_DIR}/flowmate_sync_pending.jsonl
```

- 节点启动时会尝试重试 pending 队列；
- 节点运行中每 30 秒重试一次；
- 重试成功的记录会从队列移除；
- 重试失败的记录会写回队列。

这保证了网络短暂不可用、FlowMate 后端重启、鉴权配置延迟等情况下，专注得分不会直接丢失。

## 6. 新增配置

`.env.example` 新增：

```text
FLOWMATE_SYNC_ENABLED=false
FLOWMATE_BASE_URL=http://127.0.0.1:8080
FLOWMATE_DEVICE_TOKEN=
FLOWMATE_DEVICE_ID=pi-001
FLOWMATE_USER_ID=1
FLOWMATE_TIMEOUT_SECONDS=5
```

说明：

- `FLOWMATE_SYNC_ENABLED` 默认是 `false`，不配置时不会启动同步节点。
- `FLOWMATE_BASE_URL` 指向 FlowMate 后端服务，不是前端页面地址。
- `FLOWMATE_DEVICE_TOKEN` 要和 FlowMate 后端 `.env` 中的 `FLOWMATE_DEVICE_TOKEN` 一致。
- `FLOWMATE_DEVICE_ID` 用于区分多台树莓派。
- `FLOWMATE_USER_ID` 是 FlowMate 用户 ID。
- `FLOWMATE_TIMEOUT_SECONDS` 是 HTTP 上传超时时间。

## 7. 运行拓扑变化

`runtime_topology.py` 新增 `flowmate_sync_node` 规格，但启动时受环境变量控制：

```text
FLOWMATE_SYNC_ENABLED=true  -> 启动 flowmate_sync_node
FLOWMATE_SYNC_ENABLED=false -> 默认跳过 flowmate_sync_node
```

这样做的原因是 FlowMate 同步依赖后端地址和设备 token。如果默认无条件启动，未配置机器会持续打印上传配置缺失或网络错误。

`setup.py` 新增 console script：

```text
flowmate_sync_node = pi_voice_terminal.nodes.flowmate_sync_node:main
```

## 8. FlowMate 接入文档

新增：

```text
docs/pi-flowmate-focus-sync-handoff.md
```

该文档记录了 Web 端接口、认证方式、请求体、响应体、数据库迁移和树莓派端接入步骤。

重点信息：

- Web 端接口：`POST /api/device/focus-sessions`
- 可用认证：`X-Device-Token` 或 `Authorization: Bearer`
- 后端写入 `device_focus_sessions`，再同步到 `flow_records`
- 前端现有专注分析图表继续读 `/api/flow-records/user/{userId}`，不需要额外改图表
- 不建议树莓派直接写数据库，统一走 HTTP API

## 9. 附带更新

除专注得分同步外，本次包还包含两类附带更新。

### 9.1 人脸跟踪优化

新增业务记录：

```text
docs/business-change-logs/20260605-095019__focus-face-vision-tracking-optimization.md
```

变化：

- “看着我/跟踪我”默认目标统一为 `face`；
- 人脸检测阈值从 `0.6` 调整为 `0.5`；
- 最小目标面积从 `0.015` 调整为 `0.008`；
- 新增 `SmoothedDetectionTracker`，对检测框做短窗口平滑；
- 短暂漏检最多保持 3 帧，减少云台抖动和误判丢失。

### 9.2 LLM 自定义 OLED 表情

新增业务记录：

```text
docs/business-change-logs/20260605-095444__llm-custom-oled-face-expression.md
```

变化：

- `set_face_expression` 不再只支持固定表情；
- 新增 `custom` 模式，LLM 可以传安全字段组合 OLED 小脸；
- 自定义字段包含 eyes、mouth、eyebrows、cheeks、decoration、animation 等；
- 显示节点支持按 duration 到期恢复；
- 显式 display command 不会被普通 action-result happy/error 立即覆盖。

## 10. 测试覆盖

新增测试文件：

```text
tests/test_flowmate_sync_node.py
```

新增或补充覆盖：

- `finished/stopped` focus event 映射 FlowMate payload；
- 非结束类 focus event 不上传；
- JSONL retry queue drain/replace；
- 上传失败写入 pending 队列；
- `FlowMateSyncClient` 使用 `X-Device-Token` 请求头；
- FocusEventEnvelope 新字段解析；
- `flowmate_sync_node` 受 `FLOWMATE_SYNC_ENABLED` 控制进入运行拓扑；
- 专注结束事件携带 score/stat fields。

## 11. 联调建议

### 11.1 FlowMate 后端准备

后端 `.env` 配置：

```text
FLOWMATE_DEVICE_TOKEN=替换成足够长的随机字符串
```

如果是已有数据库，需要执行 Web 端迁移：

```bash
mysql -u <user> -p <database> < python_backend/migrations/20260605_device_focus_sessions.sql
```

### 11.2 树莓派端配置

在树莓派 `.env` 中配置：

```text
FLOWMATE_SYNC_ENABLED=true
FLOWMATE_BASE_URL=http://<FlowMate后端IP>:8080
FLOWMATE_DEVICE_TOKEN=<与Web端一致>
FLOWMATE_DEVICE_ID=pi-001
FLOWMATE_USER_ID=1
FLOWMATE_TIMEOUT_SECONDS=5
```

然后重启 ROS2 应用容器。

### 11.3 手动验证

可以先用 curl 验证 FlowMate 后端：

```bash
curl -X POST "http://<FlowMate后端IP>:8080/api/device/focus-sessions" \
  -H "Content-Type: application/json" \
  -H "X-Device-Token: <FLOWMATE_DEVICE_TOKEN>" \
  -d '{
    "deviceId": "pi-001",
    "userId": 1,
    "focusSessionId": "manual-test-001",
    "score": 90,
    "startedAt": "2026-06-05T19:45:00",
    "endedAt": "2026-06-05T20:30:00",
    "effectiveSeconds": 2400,
    "targetMinutes": 45,
    "awayCount": 0,
    "unstableCount": 0,
    "phoneMissingCount": 0
  }'
```

再打开 FlowMate 专注分析页面，确认该用户出现新分数。

## 12. 本次压缩包说明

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

因此压缩包适合发送给他人阅读源码、文档、测试和制作 PPT。如果要实机运行 FlowMate 同步，需要接收方自行配置 `.env` 中的 FlowMate 地址、设备 token 和用户 ID。

