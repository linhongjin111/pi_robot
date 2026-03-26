# Business Change Record

- Timestamp: 2026-03-26 10:48:50 +0800
- Feature/Module: whisper local source mirror

## Change Direction
- From: `whisper_local` 构建固定从 GitHub 拉取 `whisper.cpp`，在当前树莓派网络环境下会超时，导致本地 ASR 服务无法构建。
- To: `whisper_local` 支持可配置源码地址，默认使用当前可达的镜像源，已成功构建并接入 `audio_segment -> ASR -> OpenClaw -> GPIO/TTS` 链路。

## Key Changes
- 将 `whisper_local` Dockerfile 的源码拉取地址改成 `ARG` 参数，并默认使用可达镜像源。
- 重新构建并启动本地 `whisper_local` 服务，验证 `/inference` 转写正常。
- 用合成测试音频验证 `audio_segment` 入口已能驱动 ASR、对话决策和本地 GPIO 动作执行。

## Impacted Files
- `docker/whisper_local/Dockerfile`
- `docs/learning-whisper-local-source-mirror.md`
