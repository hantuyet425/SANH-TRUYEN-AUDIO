"""Isolated VieNeu v3 Turbo backend for the approved private TDV sample 02."""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any

PROFILE_ENV = "TDV_VIENEU_PROFILE"
PROFILE_ID = "truyen_doc_viet_v3_02"
PROFILE_SHA256 = "4f85285350d2f6d66b0d97eae45d6fc00fdc24935e6f8c2c7f439ae63d9e7755"
SAMPLE_RATE = 48000
_MAX_TEXT = 2400
_LOCK = threading.Lock()


def load_profile(raw: str | None = None) -> dict[str, Any]:
    """Validate the single selected profile without logging any of its contents."""
    raw = os.environ.get(PROFILE_ENV, "") if raw is None else raw
    if not raw.strip():
        raise RuntimeError(f"Thiếu GitHub Actions secret {PROFILE_ENV} (hồ sơ mẫu 02).")
    try:
        data = json.loads(raw)
        if data["default_voice"] != PROFILE_ID or set(data["presets"]) != {PROFILE_ID}:
            raise ValueError("wrong profile")
        entry = data["presets"][PROFILE_ID]
        emb, codes = entry["speaker_emb"], entry["codes"]
        if (
            not isinstance(emb, list) or len(emb) != 192
            or not all(type(v) in (int, float) and math.isfinite(v) for v in emb)
            or not any(emb)
            or not isinstance(codes, list) or len(codes) != 90
            or not all(isinstance(row, list) and len(row) == 16 and
                       all(type(v) is int and 0 <= v <= 1023 for v in row) for row in codes)
        ):
            raise ValueError("invalid profile")
    except (KeyError, TypeError, ValueError, OverflowError):
        raise RuntimeError(f"Secret {PROFILE_ENV} không phải hồ sơ VieNeu mẫu 02 hợp lệ.") from None
    profile = {"speaker_emb": emb, "codes": codes}
    digest = hashlib.sha256(json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if digest != PROFILE_SHA256:
        raise RuntimeError(f"Secret {PROFILE_ENV} không khớp hồ sơ mẫu 02 đã chọn.")
    return profile


@functools.lru_cache(maxsize=1)
def get_engine():
    """Only the new voice loads this optional SDK and its public model."""
    from vieneu import Vieneu
    engine = Vieneu(mode="v3turbo", backend="onnx", precision="fp32", threads=4)
    if engine.sample_rate != SAMPLE_RATE:
        raise RuntimeError("Unexpected VieNeu sample rate.")
    return engine


def split_input(text: str, max_chars: int = _MAX_TEXT) -> list[str]:
    """Keep paragraph breaks, bound memory and never drop or reorder text."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    remaining = text.strip()
    chunks: list[str] = []
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        # Prefer a sentence/paragraph boundary, then a word boundary.
        ends = [m.end() for m in re.finditer(r"(?:[.!?;…。！？]\s+|\n+)", window)
                if m.end() >= max_chars // 2]
        spaces = [m.end() for m in re.finditer(r"\s+", window)]
        cut = ends[-1] if ends else (spaces[-1] if spaces else max_chars)
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        if not any(c.isalnum() for c in remaining) and chunks:
            chunks[-1] += " " + remaining
        else:
            chunks.append(remaining)
    if not chunks or not any(c.isalnum() for c in text):
        raise RuntimeError("VieNeu input has no speakable content.")
    return chunks


def synthesize_vieneu(text: str, rate: str, output: Path) -> None:
    """Render bounded chunks through the actual selected profile; encode one MP3."""
    profile = load_profile()  # Fail closed before loading/downloading the model.
    import numpy as np
    preset = {"speaker_emb": np.asarray(profile["speaker_emb"], dtype=np.float32),
              "codes": np.asarray(profile["codes"], dtype=np.int64)}
    speed = 1 + int(rate.rstrip("%")) / 100
    if not .5 <= speed <= 2:
        raise RuntimeError("VieNeu speed is outside 0.5–2.0.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sanh-vieneu-") as tmp:
        root = Path(tmp)
        wav_path = root / "speech.wav"
        mp3_path = root / "speech.mp3"
        # Serialized on legacy local calls; each matrix runner has its own engine.
        with _LOCK:
            tts = get_engine()
            with wave.open(str(wav_path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(SAMPLE_RATE)
                for index, chunk in enumerate(split_input(text)):
                    audio = np.asarray(tts.infer(chunk, voice=preset), dtype=np.float32)
                    if (audio.ndim != 1 or audio.size < SAMPLE_RATE // 10
                            or not np.isfinite(audio).all() or np.max(np.abs(audio)) < .003):
                        raise RuntimeError(f"VieNeu returned invalid audio at chunk {index + 1}.")
                    if index:
                        wav.writeframes(b"\0" * (2 * int(.20 * SAMPLE_RATE)))
                    wav.writeframes(np.rint(np.clip(audio, -1., 1.) * 32767).astype("<i2").tobytes())
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror", "-y", "-i", str(wav_path)]
        if speed != 1.0:
            command.extend(["-af", f"atempo={speed:.2f}"])
        command.extend(["-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "libmp3lame", "-b:a", "128k", str(mp3_path)])
        subprocess.run(command, check=True)
        if not mp3_path.is_file() or mp3_path.stat().st_size <= 128:
            raise RuntimeError("VieNeu MP3 encoding failed.")
        import shutil
        shutil.copyfile(mp3_path, output)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate-profile", action="store_true")
    parser.add_argument("--warm-model", action="store_true")
    args = parser.parse_args()
    if args.validate_profile:
        load_profile()
        print("Private TDV sample 02 profile validated.")
    elif args.warm_model:
        get_engine()
        print("Public VieNeu v3 Turbo CPU model ready.")
    else:
        parser.error("Choose --validate-profile or --warm-model.")


if __name__ == "__main__":
    main()
