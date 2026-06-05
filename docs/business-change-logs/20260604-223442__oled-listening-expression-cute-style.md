# Business Change Record

- Timestamp: 2026-06-04 22:34:42 +0800
- Feature/Module: oled-listening-expression-cute-style

## Change Direction
- From: OLED listening expression used a wide-eye face with side sound-wave marks, which was visually clear but not cute enough for the chatbot persona.
- To: OLED listening expression uses a cute expectant face with rounded eyes, subtle eye bob animation, cheeks, and a small omega-style mouth.

## Key Changes
- Replaced the listening expression renderer with a cute expectant face.
- Kept listening animation by moving the eyes slightly across frames.
- Preserved test coverage that verifies the listening frame is distinct from neutral and animated.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/display_adapter.py`
- `tests/test_expression_display.py`
