# Business Change Log

- Timestamp: 2026-03-26 13:27:09
- Feature: whisper model rollback to base

## From

本地 ASR 默认运行在 `ggml-tiny.bin`，优先追求树莓派上的低延迟响应。

## To

本地 ASR 切回 `ggml-base.bin`，优先观察中文短句和唤醒词识别稳定性。

## Key Changes

- 本机运行环境改为 `WHISPER_MODEL=/models/whisper/ggml-base.bin`
- `.env.example` 同步切回 `base`
- 新增模型选型学习记录，说明 `tiny` 与 `base` 的速度/精度取舍

## Impacted Files

- `.env`
- `.env.example`
- `docs/learning-whisper-model-tradeoff.md`

## Summary

这次变更是一次识别质量验证，不是架构回退。目标是判断当前中文唤醒词误识别，是否主要由 `tiny` 模型造成。
