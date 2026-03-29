from __future__ import annotations

import inspect
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .config import EndpointConfig


@dataclass(frozen=True)
class SherpaWakeWordDetection:
    detected: bool
    keyword: str = ""
    score: float = 0.0


@dataclass(frozen=True)
class SherpaWakeWordAssets:
    encoder: str
    decoder: str
    joiner: str
    tokens: str
    keywords_file: str


def ensure_keywords_file(
    *,
    destination: str,
    wake_phrase: str,
    aliases: tuple[str, ...],
) -> str:
    path = Path(destination).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    entries: list[str] = []
    seen: set[str] = set()
    for item in (wake_phrase, *aliases):
        normalized = item.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        entries.append(f"{normalized} @{_keyword_label(normalized)}")
    path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return str(path)


def resolve_sherpa_wake_assets(config: EndpointConfig, *, keywords_dir: str) -> SherpaWakeWordAssets:
    model_dir_raw = config.wake_word_model_dir.strip()
    if not model_dir_raw:
        raise RuntimeError("ASSISTANT_WAKE_MODEL_DIR is not configured")
    model_dir = Path(model_dir_raw).expanduser()
    if not model_dir.exists():
        raise RuntimeError(f"wake model directory does not exist: {model_dir}")

    encoder = _resolve_single_file(model_dir, ("encoder*.onnx", "*encoder*.onnx"))
    decoder = _resolve_single_file(model_dir, ("decoder*.onnx", "*decoder*.onnx"))
    joiner = _resolve_single_file(model_dir, ("joiner*.onnx", "*joiner*.onnx"))
    tokens = _resolve_single_file(model_dir, ("tokens.txt", "*tokens*.txt"))

    keywords_file = config.wake_word_keywords_file.strip()
    if keywords_file:
        keyword_path = Path(keywords_file).expanduser()
    else:
        raw_keyword_path = Path(keywords_dir) / "keywords_raw.txt"
        keyword_path = Path(keywords_dir) / "keywords.txt"
        ensure_keywords_file(
            destination=str(raw_keyword_path),
            wake_phrase=config.wake_word_phrase,
            aliases=config.wake_word_aliases,
        )
        _generate_keywords_file(
            raw_keyword_path=raw_keyword_path,
            keywords_path=keyword_path,
            tokens_path=tokens,
            model_dir=model_dir,
        )

    if not keyword_path.exists():
        raise RuntimeError(f"wake keywords file does not exist: {keyword_path}")

    return SherpaWakeWordAssets(
        encoder=str(encoder),
        decoder=str(decoder),
        joiner=str(joiner),
        tokens=str(tokens),
        keywords_file=str(keyword_path),
    )


def _generate_keywords_file(
    *,
    raw_keyword_path: Path,
    keywords_path: Path,
    tokens_path: Path,
    model_dir: Path,
) -> None:
    tokens_type, extra_args = _infer_text2token_args(model_dir)
    command = [
        "sherpa-onnx-cli",
        "text2token",
        "--tokens",
        str(tokens_path),
        "--tokens-type",
        tokens_type,
        *extra_args,
        str(raw_keyword_path),
        str(keywords_path),
    ]
    try:
        completed = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "sherpa-onnx-cli is not installed in the runtime; install sherpa-onnx and click"
        ) from exc
    except subprocess.CalledProcessError as exc:
        output = exc.stdout.strip() if isinstance(exc.stdout, str) else ""
        raise RuntimeError(
            f"failed to generate sherpa keywords file with {tokens_type}: {output or exc}"
        ) from exc

    if not keywords_path.exists():
        output = completed.stdout.strip() if isinstance(completed.stdout, str) else ""
        raise RuntimeError(
            f"sherpa-onnx-cli did not create {keywords_path}: {output}"
        )


def _infer_text2token_args(model_dir: Path) -> tuple[str, list[str]]:
    lexicon = model_dir / "en.phone"
    if lexicon.exists():
        return "phone+ppinyin", ["--lexicon", str(lexicon)]

    bpe_model = model_dir / "bpe.model"
    if bpe_model.exists():
        return "bpe", ["--bpe-model", str(bpe_model)]

    return "ppinyin", []


def _keyword_label(keyword: str) -> str:
    return keyword.strip().replace(" ", "_")


class SherpaOnnxWakeWordDetector:
    def __init__(
        self,
        *,
        sample_rate_hz: int,
        assets: SherpaWakeWordAssets,
        provider: str,
        num_threads: int,
        keywords_score: float,
        keywords_threshold: float,
        max_active_paths: int,
        num_trailing_blanks: int,
    ) -> None:
        try:
            import sherpa_onnx  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "sherpa-onnx is not installed; install it in ros2_app before enabling sherpa_onnx wake"
            ) from exc

        self._sample_rate_hz = sample_rate_hz
        self._sherpa = sherpa_onnx
        self._spotter = self._build_spotter(
            assets=assets,
            provider=provider,
            num_threads=num_threads,
            keywords_score=keywords_score,
            keywords_threshold=keywords_threshold,
            max_active_paths=max_active_paths,
            num_trailing_blanks=num_trailing_blanks,
        )
        self._stream = self._create_stream()

    def reset(self) -> None:
        reset = getattr(self._spotter, "reset_stream", None)
        if callable(reset):
            try:
                reset(self._stream)
                return
            except Exception:
                pass

        stream_reset = getattr(self._stream, "reset", None)
        if callable(stream_reset):
            try:
                stream_reset()
                return
            except Exception:
                pass

        self._stream = self._create_stream()

    def detect_pcm(self, pcm_bytes: bytes) -> SherpaWakeWordDetection:
        if not pcm_bytes:
            return SherpaWakeWordDetection(detected=False)

        samples = np.frombuffer(pcm_bytes, dtype="<i2")
        if samples.size == 0:
            return SherpaWakeWordDetection(detected=False)

        accept_waveform = getattr(self._stream, "accept_waveform", None)
        if not callable(accept_waveform):
            raise RuntimeError("sherpa-onnx stream.accept_waveform is unavailable")

        accept_waveform(self._sample_rate_hz, samples.astype(np.float32) / 32768.0)
        while self._is_ready():
            self._decode_stream()

        result = self._get_result()
        keyword, score = _extract_detection_fields(result)
        if not keyword:
            return SherpaWakeWordDetection(detected=False)

        self.reset()
        return SherpaWakeWordDetection(
            detected=True,
            keyword=keyword,
            score=score,
        )

    def _build_spotter(
        self,
        *,
        assets: SherpaWakeWordAssets,
        provider: str,
        num_threads: int,
        keywords_score: float,
        keywords_threshold: float,
        max_active_paths: int,
        num_trailing_blanks: int,
    ):
        sherpa = self._sherpa
        keyword_spotter_cls = _require_attr(sherpa, "KeywordSpotter")

        keyword_kwargs = {
            "tokens": assets.tokens,
            "encoder": assets.encoder,
            "decoder": assets.decoder,
            "joiner": assets.joiner,
            "keywords_file": assets.keywords_file,
            "num_threads": num_threads,
            "sample_rate": self._sample_rate_hz,
            "feature_dim": 80,
            "provider": provider,
            "keywords_score": keywords_score,
            "keywords_threshold": keywords_threshold,
            "max_active_paths": max_active_paths,
            "num_trailing_blanks": num_trailing_blanks,
        }
        return _call_with_supported_kwargs(keyword_spotter_cls, keyword_kwargs)

    def _create_stream(self):
        create_stream = getattr(self._spotter, "create_stream", None)
        if not callable(create_stream):
            raise RuntimeError("sherpa-onnx keyword spotter does not expose create_stream()")
        return create_stream()

    def _is_ready(self) -> bool:
        is_ready = getattr(self._spotter, "is_ready", None)
        if not callable(is_ready):
            return False
        return bool(is_ready(self._stream))

    def _decode_stream(self) -> None:
        decode_stream = getattr(self._spotter, "decode_stream", None)
        if not callable(decode_stream):
            raise RuntimeError("sherpa-onnx keyword spotter does not expose decode_stream()")
        decode_stream(self._stream)

    def _get_result(self):
        get_result = getattr(self._spotter, "get_result", None)
        if not callable(get_result):
            raise RuntimeError("sherpa-onnx keyword spotter does not expose get_result()")
        return get_result(self._stream)


def _resolve_single_file(model_dir: Path, patterns: tuple[str, ...]) -> Path:
    for pattern in patterns:
        matches = sorted(model_dir.glob(pattern))
        if matches:
            return matches[0]
    raise RuntimeError(f"missing model file in {model_dir} for patterns: {patterns}")


def _require_attr(module: Any, name: str):
    value = getattr(module, name, None)
    if value is None:
        raise RuntimeError(f"sherpa-onnx is missing {name}")
    return value


def _call_with_supported_kwargs(callable_obj, kwargs: dict[str, Any]):
    supported = kwargs
    try:
        signature = inspect.signature(callable_obj)
    except (TypeError, ValueError):
        signature = None
    if signature is not None:
        supported = {
            key: value
            for key, value in kwargs.items()
            if key in signature.parameters and value is not None
        }
    try:
        return callable_obj(**supported)
    except TypeError:
        fallback = {key: value for key, value in kwargs.items() if value is not None}
        return callable_obj(**fallback)


def _extract_detection_fields(result: Any) -> tuple[str, float]:
    if result is None:
        return "", 0.0

    if isinstance(result, str):
        parsed = _extract_detection_from_json(result)
        if parsed[0]:
            return parsed
        return result.strip(), 1.0 if result.strip() else 0.0

    for attr in ("keyword", "text"):
        value = getattr(result, attr, "")
        if isinstance(value, str) and value.strip():
            score = getattr(result, "score", 0.0)
            return value.strip(), float(score) if isinstance(score, (int, float)) else 0.0

    json_method = getattr(result, "json", None)
    if callable(json_method):
        try:
            return _extract_detection_from_json(json_method())
        except Exception:
            return "", 0.0

    return "", 0.0


def _extract_detection_from_json(raw: str) -> tuple[str, float]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return "", 0.0
    if not isinstance(payload, dict):
        return "", 0.0
    keyword = payload.get("keyword") or payload.get("text") or payload.get("result")
    score = payload.get("score", 0.0)
    if not isinstance(keyword, str):
        return "", 0.0
    return keyword.strip(), float(score) if isinstance(score, (int, float)) else 0.0
