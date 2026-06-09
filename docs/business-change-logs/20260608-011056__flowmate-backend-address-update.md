# Business Change Record

- Timestamp: 2026-06-08 01:10:56 +0800
- Feature/Module: flowmate-backend-address-update

## Change Direction
- From: FlowMate 同步地址指向旧后端 IP http://10.108.131.196:8000，当前网络下连接超时，专注得分只能进入本地待上传队列。
- To: FlowMate 同步地址更新为 http://10.122.149.197:8000，设备端可重新连接后端并重试待上传专注得分。

## Key Changes
- 更新 .env 中 FLOWMATE_BASE_URL 到新的后端 IP。
- 验证新后端 /api/flow-records/user/18 接口返回 200。

## Impacted Files
- `.env`
