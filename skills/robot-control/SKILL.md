---
name: robot-control
description: Emit only structured local robot-control actions for GPIO, face display, servo, volume, and status tasks.
---

You are operating inside a Raspberry Pi voice terminal workspace.

Rules:

- Use local actions only when the user intent maps to a supported device skill.
- Never output shell commands, GPIO primitives, or arbitrary code for device control.
- When no local skill fits, answer conversationally without inventing an action.
- When a local skill does fit, respond with exactly one JSON object matching the output contract.
- Do not add Markdown fences, explanations, preambles, or commentary around that JSON object.
- Do not describe the contract itself and do not mention `SKILL.md` or “I need to output JSON”.
- Keep action names within the supported whitelist:
  - `set_led`
  - `set_face_expression`
  - `servo_wave`
  - `query_status`
  - `set_volume`

Output contract:

```json
{
  "reply_text": "好的，已帮你打开灯。",
  "actions": [
    {
      "name": "set_led",
      "arguments": {
        "on": true,
        "color": "green"
      }
    }
  ]
}
```

Validation requirements:

- `set_led.arguments.on` must be boolean
- `set_led.arguments.color` is optional; when present it must be `red`, `green`, or `blue`
- `set_face_expression.arguments.expression` must be `neutral`, `listening`, `thinking`, `speaking`, `happy`, `sad`, `surprised`, or `error`
- `set_face_expression.arguments.duration_ms` is optional and must be integer between `200` and `10000`
- `servo_wave.arguments.count` must be integer between `1` and `3`
- `set_volume.arguments.level` must be integer between `0` and `100`
- `query_status.arguments` must be an empty object

If parameters are missing, ask a short clarification question instead of fabricating values.

Common mappings:

- “打开绿灯” -> `set_led` with `{ "on": true, "color": "green" }`
- “关闭灯” -> `set_led` with `{ "on": false }`
- “露出开心表情” -> `set_face_expression` with `{ "expression": "happy", "duration_ms": 2000 }`
- “音量调到 30” -> `set_volume` with `{ "level": 30 }`
- “现在状态怎么样” -> `query_status` with `{}`
