from pathlib import Path
from subprocess import CompletedProcess

from pi_voice_terminal.core.config import EndpointConfig
from pi_voice_terminal.core.envelopes import AssistantStateEnvelope
from pi_voice_terminal.core.kws_sherpa import ensure_keywords_file, resolve_sherpa_wake_assets


def test_ensure_keywords_file_deduplicates_aliases(tmp_path: Path) -> None:
    output = tmp_path / "keywords.txt"

    ensure_keywords_file(
        destination=str(output),
        wake_phrase="你好小派",
        aliases=("你好小派", "您好小派", "你好小派", "你好小拍"),
    )

    assert output.read_text(encoding="utf-8").splitlines() == [
        "你好小派 @你好小派",
        "您好小派 @您好小派",
        "你好小拍 @你好小拍",
    ]


def test_resolve_sherpa_wake_assets_generates_keywords_when_missing(
    tmp_path: Path, monkeypatch
) -> None:
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    for file_name in ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"):
        (model_dir / file_name).write_text("stub", encoding="utf-8")

    monkeypatch.setenv("ASSISTANT_WAKE_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("ASSISTANT_WAKE_WORD_PHRASE", "你好小派")
    monkeypatch.setenv("ASSISTANT_WAKE_WORD_ALIASES", "您好小派,你好小拍")
    monkeypatch.delenv("ASSISTANT_WAKE_KEYWORDS_FILE", raising=False)

    def fake_run(command, check, stdout, stderr, text):
        assert "--tokens-type" in command
        output_path = Path(command[-1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("ni3 hao3 xiao3 pai4 @你好小派\n", encoding="utf-8")
        return CompletedProcess(command, 0, stdout="ok")

    monkeypatch.setattr("pi_voice_terminal.core.kws_sherpa.subprocess.run", fake_run)

    config = EndpointConfig.from_env()
    assets = resolve_sherpa_wake_assets(config, keywords_dir=str(tmp_path / "runtime"))

    assert assets.encoder.endswith("encoder.onnx")
    assert assets.decoder.endswith("decoder.onnx")
    assert assets.joiner.endswith("joiner.onnx")
    assert assets.tokens.endswith("tokens.txt")
    assert Path(tmp_path / "runtime" / "keywords_raw.txt").read_text(encoding="utf-8").splitlines() == [
        "你好小派 @你好小派",
        "您好小派 @您好小派",
        "你好小拍 @你好小拍",
    ]
    assert Path(assets.keywords_file).exists()


def test_assistant_state_envelope_from_json_round_trip() -> None:
    envelope = AssistantStateEnvelope(
        session_id="session-1",
        state_from="IDLE",
        state_to="LISTENING",
        reason="start_listening",
        created_at_ms=123,
        payload={"source": "wake_word"},
    )

    decoded = AssistantStateEnvelope.from_json(envelope.to_json())

    assert decoded == envelope
