# 树莓派专注检测同步 FlowMate 修改文档

本文档描述 Web 端已经完成的改动，以及树莓派项目后续需要按什么方式接入。

## Web 端已完成

### 新增接口

`POST /api/device/focus-sessions`

认证方式任选一种：

```http
X-Device-Token: <FLOWMATE_DEVICE_TOKEN>
```

或：

```http
Authorization: Bearer <FLOWMATE_DEVICE_TOKEN>
```

请求体：

```json
{
  "deviceId": "pi-001",
  "userId": 1,
  "focusSessionId": "abc123",
  "score": 86,
  "startedAt": "2026-06-05T19:45:00",
  "endedAt": "2026-06-05T20:30:00",
  "effectiveSeconds": 2400,
  "targetMinutes": 45,
  "awayCount": 1,
  "unstableCount": 0,
  "phoneMissingCount": 0
}
```

成功响应示例：

```json
{
  "success": true,
  "created": true,
  "message": "设备专注记录同步成功",
  "data": {
    "session_record_id": 1,
    "device_id": "pi-001",
    "focus_session_id": "abc123",
    "user_id": 1,
    "flow_record_id": 88,
    "score": 86,
    "score_time": "2026-06-05T20:30:00",
    "effective_seconds": 2400,
    "target_minutes": 45,
    "away_count": 1,
    "unstable_count": 0,
    "phone_missing_count": 0
  }
}
```

重复上传同一个 `deviceId + focusSessionId` 时，接口返回 `created: false`，不会重复写入 `flow_records`。

### 数据流

```text
树莓派专注结束
  -> POST /api/device/focus-sessions
  -> device_focus_sessions 幂等记录
  -> flow_records 写入 score_time / flow_score
  -> TreeHome.vue 现有专注分析图表读取 /api/flow-records/user/{userId}
```

前端仪表盘不需要改，因为它已经使用现有 `flow_records` 数据源。

### Web 端部署配置

在 FlowMate 后端 `.env` 增加：

```env
FLOWMATE_DEVICE_TOKEN=替换成足够长的随机字符串
```

如果是现有数据库，不想重建所有表，执行：

```bash
mysql -u <user> -p <database> < python_backend/migrations/20260605_device_focus_sessions.sql
```

如果是空库或可重建库，原有 `python_backend/init_db_orm.py` 已导入新模型，`Base.metadata.create_all` 会创建新表。

## 树莓派项目需要修改

以下步骤在 `pi-voice-terminal` 项目里做。

### 1. 增加配置项

建议在 `EndpointConfig` 增加这些环境变量：

```env
FLOWMATE_SYNC_ENABLED=true
FLOWMATE_BASE_URL=http://<FlowMate后端IP>:8080
FLOWMATE_DEVICE_TOKEN=<与Web端一致>
FLOWMATE_DEVICE_ID=pi-001
FLOWMATE_USER_ID=1
FLOWMATE_TIMEOUT_SECONDS=5
```

说明：

- `FLOWMATE_BASE_URL` 指向 FlowMate 后端，不是前端页面地址。
- `FLOWMATE_USER_ID` 是 FlowMate 登录用户对应的 `user_id`。
- `FLOWMATE_DEVICE_ID` 用来区分多台树莓派。

### 2. 让专注结束事件带最终统计

当前树莓派端 `FocusEventEnvelope` 只有：

```text
focus_session_id, event_type, severity, message, created_at_ms, snapshot_path, source
```

为了让同步节点不用解析中文 summary，建议扩展事件 payload 或新增专用 finished envelope。最小改法是在 `FocusEventEnvelope` 增加可选字段：

```python
score: int | None = None
started_at_ms: int | None = None
ended_at_ms: int | None = None
target_minutes: int = 0
effective_seconds: int = 0
away_count: int = 0
unstable_count: int = 0
phone_missing_count: int = 0
```

然后在 `focus_guardian_node._finish_session()` 中，拿到：

```python
stats = self._session.stop(now_ms())
```

发布 `finished` 或 `stopped` 事件时把 `stats` 填进去。

### 3. 新增 FlowMate 同步节点

新增：

```text
ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/flowmate_sync_node.py
```

职责：

1. 订阅 `/assistant/focus_event`。
2. 只处理 `event_type in {"finished", "stopped"}`。
3. 必须有 `score` 和 `focus_session_id` 才上传。
4. POST 到 FlowMate：

```http
POST {FLOWMATE_BASE_URL}/api/device/focus-sessions
X-Device-Token: {FLOWMATE_DEVICE_TOKEN}
Content-Type: application/json
```

字段映射：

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

时间戳要从毫秒转 ISO 字符串：

```python
from datetime import datetime, timezone

def ms_to_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()
```

### 4. 注册启动项

在 `setup.py` 的 `console_scripts` 增加：

```python
"flowmate_sync_node = pi_voice_terminal.nodes.flowmate_sync_node:main",
```

在 `assistant.launch.py` 里加入该节点，并用 `FLOWMATE_SYNC_ENABLED` 控制是否启动。

### 5. 上传失败处理

树莓派端建议实现最小可靠性：

- HTTP 超时设置 5 秒。
- 失败时把 payload 追加到本地 JSONL 队列，例如 `flowmate_sync_pending.jsonl`。
- 节点启动后或下一次成功前重试队列。
- 因为 Web 端已经用 `deviceId + focusSessionId` 去重，重复重试是安全的。

### 6. 手动联调

先不用树莓派，直接用 curl 验证 Web 端：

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

然后打开 FlowMate 的专注分析仪表盘，确认该用户的图表出现新分数。

### 7. 不建议现在做的事

- 不要继续使用旧 `FlowScoring/upload_api.py` 作为树莓派同步入口。那条链路是视频上传 + OpenFace 评分，和树莓派端已经算好的专注评分重复。
- 不要第一版做实时状态 WebSocket。先把“结束后同步分数”闭环跑通，再做实时展示。
- 不要让树莓派直接写数据库。统一走 HTTP API，便于鉴权、去重和日志排查。
