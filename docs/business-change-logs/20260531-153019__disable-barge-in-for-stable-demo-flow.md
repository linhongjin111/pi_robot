# Business Change Record

- Timestamp: 2026-05-31 15:30:19 +0800
- Feature/Module: disable-barge-in-for-stable-demo-flow

## Change Direction
- From: 播放中再次说唤醒词会被当作 barge-in，启动新 session；新 session 若录音失败或为空，会继续播报“没听清”，看起来像上一轮结束后多说一句。
- To: 演示默认关闭 barge-in，SPEAKING 状态下 wake listener 被阻塞，必须等当前播报完成回到 IDLE 后才能再次唤醒。

## Key Changes
- 将 ASSISTANT_BARGE_IN_ENABLED 默认改为 false，并写入 .env。
- 保留已有播放抑制与本地 wake ack，但避免播放中重复唤醒产生新 session。

## Impacted Files
- `.env`
- `.env.example`
- `compose.yaml`
