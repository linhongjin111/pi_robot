# Business Change Record

- Timestamp: 2026-06-05 09:54:44 +0800
- Feature/Module: llm-custom-oled-face-expression

## Change Direction
- From: LLM tools could only request fixed preset OLED expressions such as happy, sad, listening, thinking, and speaking.
- To: LLM tools can request either fixed preset expressions or a validated custom OLED face composed from safe eyes, mouth, eyebrows, cheeks, decoration, and animation fields.

## Key Changes
- Added CustomFaceSpec validation for composable OLED face fields.
- Extended set_face_expression tool schema and DisplayCommandEnvelope with custom mode and face payload support.
- Added custom face rendering and display-node override handling with duration-based expiry.
- Prevented generic action-result happy/error feedback from immediately overriding explicit display commands.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/face_expression.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/display_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/face_display_command_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/expression_display_node.py`
- `tests/test_expression_display.py`
