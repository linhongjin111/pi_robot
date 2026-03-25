# Business Change Record

- Timestamp: 2026-03-25 23:13:50 +0800
- Feature/Module: openclaw host gateway bridge
- Summary: 打通宿主机 OpenClaw Gateway 到本地动作结构的真实桥接链路。

## Change Direction
- From: Python bridge只能做普通 token 连接，无法通过 Gateway 的设备鉴权；宿主机网关和容器网关会争抢 18789；robot-control 技能通过跳出根目录的软链接注册，宿主机并不会真正加载；assistant 流式文本也没有被稳定还原成 reply_text + actions。
- To: Python bridge现在支持 OpenClaw 设备鉴权、宿主机网关事件兼容、assistant 流式文本去重拼接和结构化 JSON 动作提取；默认运行复用宿主机网关，容器网关改成可选 profile；robot-control 技能通过本地同步脚本进入宿主机技能目录，并能把普通指令稳定转成 reply_text + actions。

## Key Changes
- 新增 Ed25519 设备身份、challenge 签名和 device token 缓存，修复 Gateway 的 device-required 握手失败。
- 调整 WebSocket 事件收集逻辑，兼容 agent 子 session、流式 assistant 分片和 JSON 合约回复。
- 把 compose 中的 openclaw_gateway 改成可选 profile，避免与宿主机 systemd 网关服务冲突。
- 新增 robot-control 技能同步脚本，并强化技能约束，要求设备控制场景只输出 JSON 合约。

## Impacted Files
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/device_auth.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `skills/robot-control/SKILL.md`
- `scripts/sync_openclaw_skill.sh`
- `docs/learning-openclaw-host-gateway-bridge.md`
- `tests/test_clients_and_envelopes.py`
- `tests/test_device_auth.py`
