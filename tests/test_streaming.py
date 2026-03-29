from pi_voice_terminal.core.streaming import ReplyTextChunker, looks_like_structured_stream


def test_reply_text_chunker_emits_sentence_on_hard_boundary() -> None:
    chunker = ReplyTextChunker(min_chars=2, max_chars=20)

    chunks = chunker.push("你好，这里是树莓派语音助手。")

    assert chunks == ["你好，这里是树莓派语音助手。"]
    assert chunker.flush() == ""


def test_reply_text_chunker_emits_soft_boundary_when_buffer_grows() -> None:
    chunker = ReplyTextChunker(min_chars=4, max_chars=8)

    chunks = chunker.push("今天天气不错，我们可以继续测试")

    assert chunks == ["今天天气不错，"]
    assert chunker.flush() == "我们可以继续测试"


def test_reply_text_chunker_suppresses_structured_json_prefix() -> None:
    chunker = ReplyTextChunker(min_chars=2, max_chars=10)

    chunks = chunker.push('{"reply_text":"好的","actions":[{"name":"set_led","arguments":{"on":true}}]}')

    assert chunks == []
    assert chunker.flush() == ""


def test_looks_like_structured_stream_detects_json_contract() -> None:
    assert looks_like_structured_stream('{"reply_text":"好的","actions":[]}')
    assert looks_like_structured_stream('```json {"reply_text":"好的"} ```')
    assert not looks_like_structured_stream("这是正常对话，不是 JSON。")
