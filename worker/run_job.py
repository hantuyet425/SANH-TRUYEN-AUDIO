from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import subprocess
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Awaitable, Callable

import edge_tts

MAX_CONCURRENT_SEGMENTS = 4  # Legacy in-process path
DEFAULT_MAX_PARALLEL_JOBS = 50  # GitHub Actions per-group matrix
CHAPTERS_PER_GROUP = 2
PIPER_VOICE = "piper-ngochuyen"
VIENEU_VOICE = "vieneu-ngochuyen-v2"
CUSTOM_VIENEU_VOICE = "vieneu-giong-rieng"
CUSTOM_VIENEU_PRESET = Path(__file__).resolve().parents[1] / "voices" / "giong-rieng.vieneu.json"
NGOC_HUYEN_VIENEU_PRESET = Path(__file__).resolve().parents[1] / "voices" / "ngoc-huyen-v2.vieneu.json"
SUPPORTED_VOICES = {"vi-VN-NamMinhNeural", "vi-VN-HoaiMyNeural", PIPER_VOICE, VIENEU_VOICE, CUSTOM_VIENEU_VOICE}
# Accept requests from an already-running desktop app, but use only the new voice.
VOICE_ALIASES = {"vieneu-ngochuyen": VIENEU_VOICE}
MAX_SEGMENT_CHARACTERS = 5000
TTS_RETRY_ATTEMPTS = 5
TTS_RETRY_BASE_DELAY_SECONDS = 3
CHAPTER_RE = re.compile(
    r"(?im)^\s*((?:chương|chapter|chap\.?|hồi)\s+[^\n]{1,100}|"
    r"第[0-9０-９零〇○一二两兩三四五六七八九十百千万萬亿億]+[章节回节節集话話篇卷部][^\n]{0,100})\s*$"
)


def normalize_voice(value: Any) -> str:
    requested = str(value or "vi-VN-NamMinhNeural").strip()
    voice = VOICE_ALIASES.get(requested, requested)
    if voice not in SUPPORTED_VOICES:
        raise RuntimeError(
            f"Mã giọng không được hỗ trợ: {requested[:80]!r}. "
            "Hãy cập nhật tool hoặc chọn một giọng có trong danh sách."
        )
    return voice


def chapters_per_group_for_voice(value: Any) -> int:
    voice = normalize_voice(value)
    return 1 if voice in {"vi-VN-NamMinhNeural", "vi-VN-HoaiMyNeural"} else CHAPTERS_PER_GROUP


def voice_runtime_flags(value: Any) -> dict[str, bool]:
    """Use the same normalization for dependency installation and synthesis."""
    voice = normalize_voice(value)
    return {"piper": voice == PIPER_VOICE, "vieneu": voice == VIENEU_VOICE,
            "custom_vieneu": voice == CUSTOM_VIENEU_VOICE}


def read_payload(path: Path) -> dict[str, Any]:
    """Read a plain JSON job payload from the temporary GitHub branch."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The audio job payload is not valid UTF-8 JSON.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("The audio job payload must be a JSON object.")
    if not isinstance(payload.get("text"), str) or not payload["text"].strip():
        raise RuntimeError("The audio job contains no text.")
    if "voice" in payload:
        payload["voice"] = normalize_voice(payload["voice"])
    return payload


def split_chapters(text: str) -> list[tuple[str, str]]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    matches = list(CHAPTER_RE.finditer(normalized))
    if not matches:
        return [("Toàn bộ truyện", normalized)] if normalized else []

    chapters: list[tuple[str, str]] = []
    if normalized[:matches[0].start()].strip():
        chapters.append(("Phần mở đầu", normalized[:matches[0].start()].strip()))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(normalized)
        body = normalized[match.end():end].strip()
        if body:
            chapters.append((match.group(1).strip(), body))
    return chapters


def _contains_spoken_content(text: str) -> bool:
    """Return True when text contains at least one letter or digit for TTS."""
    return any(character.isalnum() for character in text)


def split_text(text: str, max_chars: int = MAX_SEGMENT_CHARACTERS) -> list[str]:
    if max_chars < 1:
        raise ValueError("max_chars must be a positive integer.")
    text = re.sub(r"\s+", " ", text).strip()
    parts: list[str] = []
    while len(text) > max_chars:
        window = text[:max_chars]
        cut = max(window.rfind(mark) for mark in ("。", "！", "？", "!", "?", ".", "；", ";", "，", ",", " "))
        if cut < max_chars // 2:
            cut = max_chars
        else:
            cut += 1

        # Avoid creating a trailing segment that contains only punctuation.
        remainder = text[cut:].strip()
        if remainder and not _contains_spoken_content(remainder):
            tail_reserve = min(200, max(1, max_chars // 10))
            search_start = max_chars // 2
            search_end = max(search_start + 1, max_chars - tail_reserve)
            sentence_cut = max(
                window.rfind(mark, search_start, search_end)
                for mark in ("。", "！", "？", "!", "?", "；", ";")
            )
            if sentence_cut < search_start:
                sentence_cut = window.rfind(" ", search_start, search_end + 1)
            if sentence_cut >= search_start:
                cut = sentence_cut + 1
            else:
                cut = max_chars - tail_reserve

        parts.append(text[:cut].strip())
        text = text[cut:].strip()

    if text and _contains_spoken_content(text):
        parts.append(text)
    elif text and parts and len(parts[-1]) + len(text) <= max_chars:
        parts[-1] += text

    return [
        part for part in parts
        if part and _contains_spoken_content(part)
    ]


def build_audio_plan(
    text: str, max_chars: int = MAX_SEGMENT_CHARACTERS
) -> tuple[list[dict[str, Any]], list[str]]:
    """Legacy character-limited plan used by the local and shard synthesis paths."""
    if max_chars < 1:
        raise ValueError("max_chars must be a positive integer.")
    chapters = split_chapters(text)
    chapter_manifest: list[dict[str, Any]] = []
    segment_texts: list[str] = []
    for chapter_index, (title, body) in enumerate(chapters, start=1):
        # Chapter headings are removed from the body by split_chapters().
        # Put real source headings back at the start of the spoken chapter so
        # the audiobook does not jump straight into the chapter body.
        # Synthetic labels are metadata only and must not be narrated.
        spoken_text = body
        if title not in {"Phần mở đầu", "Toàn bộ truyện"}:
            spoken_text = f"{title}. {body}"

        chunks = (
            split_text(spoken_text)
            if max_chars == MAX_SEGMENT_CHARACTERS
            else split_text(spoken_text, max_chars=max_chars)
        )
        if not chunks:
            continue
        first_segment = len(segment_texts) + 1
        segment_texts.extend(chunks)
        chapter_manifest.append({
            "index": chapter_index,
            "title": title,
            "characters": len(body),
            "segments": len(chunks),
            "first_segment": first_segment,
            "last_segment": len(segment_texts),
        })
    if not segment_texts:
        raise RuntimeError("No audio segments could be created.")
    return chapter_manifest, segment_texts


def build_chapter_audio_plan(
    text: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Create exactly one speech segment and MP3 job for each source chapter."""
    chapters = split_chapters(text)
    if not chapters:
        raise RuntimeError("No chapters with readable content could be created.")

    # Keep opening narration in the first real chapter instead of creating
    # a separate non-chapter job. The original reading order is preserved.
    opening_text = ""
    if len(chapters) > 1 and chapters[0][0] == "Phần mở đầu":
        opening_text = chapters[0][1].strip()
        chapters = chapters[1:]

    chapter_manifest: list[dict[str, Any]] = []
    segment_texts: list[str] = []
    for chapter_title, body in chapters:
        body = body.strip()
        spoken_text = body
        if chapter_title not in {"Phần mở đầu", "Toàn bộ truyện"}:
            heading = chapter_title.rstrip()
            separator = " " if heading.endswith((".", "!", "?", ":", "。", "！", "？")) else ". "
            spoken_text = f"{heading}{separator}{body}"
        if not segment_texts and opening_text:
            spoken_text = f"{opening_text}\n\n{spoken_text}"
        spoken_text = spoken_text.strip()
        if not _contains_spoken_content(spoken_text):
            continue

        segment_index = len(segment_texts) + 1
        segment_texts.append(spoken_text)
        chapter_manifest.append({
            "index": len(chapter_manifest) + 1,
            "title": chapter_title,
            "characters": len(body) + (len(opening_text) if segment_index == 1 else 0),
            "segments": 1,
            "first_segment": segment_index,
            "last_segment": segment_index,
        })

    if not segment_texts:
        raise RuntimeError("No audio segments could be created.")
    return chapter_manifest, segment_texts


def build_group_audio_plan(text: str, chapters_per_group: int = CHAPTERS_PER_GROUP) -> tuple[list[dict[str, Any]], list[str]]:
    """Group consecutive chapters into one spoken segment, retaining chapter metadata."""
    if chapters_per_group not in {1, 2}:
        raise ValueError("chapters_per_group must be 1 or 2.")
    chapters, chapter_texts = build_chapter_audio_plan(text)
    groups = [
        "\n\n".join(chapter_texts[start:start + chapters_per_group])
        for start in range(0, len(chapter_texts), chapters_per_group)
    ]
    for index, chapter in enumerate(chapters):
        group_index = index // chapters_per_group + 1
        chapter["first_segment"] = group_index
        chapter["last_segment"] = group_index
    return chapters, groups


def build_segment_matrix(text: str, chapters_per_group: int = CHAPTERS_PER_GROUP) -> dict[str, Any]:
    """Build one visible GitHub Actions matrix job per chapter group."""
    chapters, segments = build_group_audio_plan(text, chapters_per_group)
    if len(segments) > 256:
        raise RuntimeError(
            f"This story contains {len(chapters)} chapters, requiring {len(segments)} groups "
            f"of up to {chapters_per_group} chapters. GitHub Actions supports at most "
            "256 matrix jobs per workflow run. Split the book into smaller input files."
        )
    return {
        "include": [
            {"segment_index": index, "segment_label": f"{index:03d}"}
            for index in range(1, len(segments) + 1)
        ]
    }


def write_segment_matrix_outputs(
    text: str,
    github_output: str | Path | None,
    chapters_per_group: int = CHAPTERS_PER_GROUP,
) -> dict[str, Any]:
    matrix = build_segment_matrix(text, chapters_per_group)
    result = {
        "segment_count": len(matrix["include"]),
        "segment_matrix": matrix,
    }
    if github_output:
        with Path(github_output).open("a", encoding="utf-8") as stream:
            stream.write(
                "segment_matrix="
                + json.dumps(matrix, ensure_ascii=False, separators=(",", ":"))
                + "\n"
            )
            stream.write(f"segment_count={len(matrix['include'])}\n")
    return result


def rate_string(rate: float) -> str:
    value = max(0.5, min(2.0, float(rate)))
    delta = round((value - 1.0) * 100)
    return f"{delta:+d}%"


def piper_input(text: str, limit: int = 600) -> str:
    """Use bounded utterances and the desktop engine's typography normalization."""
    text = unicodedata.normalize("NFC", text)
    text = text.translate(str.maketrans({"。": ".", "！": "!", "？": "?", "，": ",",
                                       "、": ",", "；": ";", "：": ":"}))
    text = re.sub(r"(?<=\d)[ \t]*[-‐‑–—][ \t]*(?=\d)", " đến ", text)
    text = re.sub(r"(?<![\w])[-−](?=\d)", " âm ", text)
    text = re.sub(r"(?<=\w)[ \t]*[-‐‑]+[ \t]*(?=\w)", " ", text)
    text = re.sub(r"(?m)^[ \t]*[-‐‑–—]+[ \t]*", "", text)
    text = re.sub(r"[-‐‑–—]+", ", ", text)
    text = re.sub(r'[【】\[\]{}()〈〉《》「」『』“”„«»"]', " ", text)
    text = re.sub(r"(?<!\w)['‘’]+|['‘’]+(?!\w)", " ", text)
    text = re.sub(r"(?<=\d)[ \t]*%", " phần trăm", text)
    text = re.sub(r"(?<=\d)[ \t]*/[ \t]*(?=\d)", " trên ", text)
    text = re.sub(r"×[ \t]*(?=\d)", " nhân ", text)
    text = re.sub(r"[→⇒]", " thành ", text)
    text = re.sub(r"(?:\.{2,}|…+)", ".", text)
    text = re.sub(r"[!?]{2,}", lambda m: m.group()[0], text)
    text = re.sub(r"[~～*#_•◆★☆|`\\]", " ", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(line for line in lines if any(c.isalnum() for c in line)).strip()
    parts = []
    while len(text) > limit:
        window = text[:limit + 1]
        breaks = [m.end() for m in re.finditer(r"(?:[.!?;:]\s+|\n+)", window)
                  if limit // 2 <= m.end() <= limit]
        cut = breaks[-1] if breaks else max(window.rfind(" ", 0, limit + 1),
                                              window.rfind("\n", 0, limit + 1))
        if cut <= 0:
            cut = limit
            while cut > 1 and unicodedata.combining(text[cut]):
                cut -= 1
        parts.append(" ".join(text[:cut].split()))
        text = text[cut:].strip()
    if text:
        parts.append(" ".join(text.split()))
    if not parts:
        raise RuntimeError("Piper input is empty after typography normalization.")
    return "\n".join(parts) + "\n"


def synthesize_piper(text: str, rate: str, output: Path) -> None:
    """Run Piper in a separate process, loading its model once per group."""
    model = Path(os.environ.get("PIPER_MODEL_PATH", "models/ngochuyennew.onnx"))
    if not model.is_file() or not Path(str(model) + ".json").is_file():
        raise RuntimeError("Piper model/config missing; provision the verified model first.")
    speed = 1.0 + int(rate.rstrip("%")) / 100.0
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sanh-piper-") as tmp:
        root = Path(tmp)
        wav = root / "speech.wav"
        source = root / "speech.txt"
        source.write_text(piper_input(text), encoding="utf-8")
        import sys
        # Piper 1.3.0 computes silence bytes as int(rate * seconds * 2).
        # At 22050 Hz, 0.25 gives 11025 bytes and misaligns 16-bit PCM.
        # 0.24 gives 10584 bytes (5292 whole samples), preserving alignment.
        subprocess.run(
            [sys.executable, "-m", "piper", "--model", str(model.resolve()),
             "-f", str(wav), "--length-scale", str(1.0 / speed),
             "--sentence-silence", "0.24", "--input-file", str(source)],
            check=True,
        )
        if not wav.is_file() or wav.stat().st_size <= 44:
            raise RuntimeError("Piper returned no audio.")
        encoded = root / "speech.mp3"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror", "-y",
             "-i", str(wav), "-ac", "1", "-ar", "22050",
             "-c:a", "libmp3lame", "-b:a", "128k", str(encoded)],
            check=True,
        )
        if not encoded.is_file() or encoded.stat().st_size == 0:
            raise RuntimeError("Piper MP3 encoding failed.")
        import shutil
        shutil.copyfile(encoded, output)


def load_custom_vieneu_voice(path: Path | None = None) -> dict[str, Any]:
    """Validate the enrolled voice. Never substitute a built-in voice on failure."""
    path = CUSTOM_VIENEU_PRESET if path is None else Path(path)
    try:
        if path.stat().st_size > 48_000:
            raise ValueError("Preset is too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema_version") != 1 or data.get("engine") != "vieneu-v3turbo":
            raise ValueError("Unsupported preset format")
        voice = data["voice"]
        embedding, codes = voice["speaker_emb"], voice["codes"]
        if not isinstance(embedding, list) or len(embedding) != 192:
            raise ValueError("Invalid speaker embedding size")
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in embedding):
            raise ValueError("Invalid speaker embedding values")
        if not any(x != 0 for x in embedding):
            raise ValueError("Empty speaker embedding")
        if not isinstance(codes, list) or not 1 <= len(codes) <= 400:
            raise ValueError("Invalid reference code length")
        if any(not isinstance(row, list) or len(row) != 16 or
               any(type(x) is not int or not 0 <= x < 1024 for x in row) for row in codes):
            raise ValueError("Invalid reference codes")
        return voice
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError("Giọng VieNeu: preset thiếu hoặc không hợp lệ; hãy cập nhật worker.") from exc


def synthesize_vieneu(text: str, rate: str, output: Path, *, custom_voice: bool = False) -> None:
    """Use only the selected enrolled voice; no legacy built-in preset lookup."""
    preset = load_custom_vieneu_voice(CUSTOM_VIENEU_PRESET if custom_voice else NGOC_HUYEN_VIENEU_PRESET)
    import shutil
    import numpy as np
    import soundfile as sf
    from vieneu import Vieneu

    speed = 1.0 + int(rate.rstrip("%")) / 100.0
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sanh-vieneu-") as tmp:
        root = Path(tmp)
        tts = Vieneu(mode="v3turbo", backend="onnx", precision="fp32")
        selected_voice = {
            **preset,
            "speaker_emb": np.asarray(preset["speaker_emb"], dtype=np.float32),
            "codes": np.asarray(preset["codes"], dtype=np.int64),
        }
        print("VieNeu preset: Giọng riêng" if custom_voice else "VieNeu preset: Ngọc Huyền mới", flush=True)
        wav = root / "speech.wav"
        # Keep foreign names unmodified; VieNeu's bilingual phonemizer handles them.
        chunks = split_text(unicodedata.normalize("NFC", text), max_chars=900)
        if not chunks:
            raise RuntimeError("No spoken text for VieNeu.")
        with sf.SoundFile(str(wav), mode="w", samplerate=48000,
                          channels=1, subtype="PCM_16") as stream:
            for index, chunk in enumerate(chunks, 1):
                options = {"max_chars": 180, "apply_watermark": False}
                samples = np.asarray(tts.infer(chunk, voice=selected_voice,
                                               **options), dtype=np.float32).reshape(-1)
                if samples.size < 4800 or not np.isfinite(samples).all():
                    raise RuntimeError(f"VieNeu returned invalid audio in chunk {index}.")
                peak = float(np.max(np.abs(samples)))
                if peak < 1e-5:
                    raise RuntimeError(f"VieNeu returned silent audio in chunk {index}.")
                if peak > 0.95:
                    samples *= 0.95 / peak
                if index > 1:
                    stream.write(np.zeros(11520, dtype=np.float32))
                stream.write(samples)
                print(f"VieNeu chunk {index}/{len(chunks)} complete", flush=True)
        # atempo preserves pitch; speed is independent of voice identity.
        encoded = root / "speech.mp3"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror", "-y",
             "-i", str(wav), "-af", f"atempo={speed}", "-ac", "1", "-ar", "48000",
             "-c:a", "libmp3lame", "-b:a", "128k", str(encoded)], check=True,
        )
        if not encoded.is_file() or not encoded.stat().st_size:
            raise RuntimeError("VieNeu MP3 encoding failed.")
        shutil.copyfile(encoded, output)


async def synthesize_chunk(text: str, voice: str, rate: str, output: Path) -> None:
    voice = normalize_voice(voice)
    if voice == CUSTOM_VIENEU_VOICE:
        await asyncio.to_thread(synthesize_vieneu, text, rate, output, custom_voice=True)
        return
    if voice == VIENEU_VOICE:
        await asyncio.to_thread(synthesize_vieneu, text, rate, output)
        return
    if voice == PIPER_VOICE:
        await asyncio.to_thread(synthesize_piper, text, rate, output)
        return
    last_error: Exception | None = None
    for attempt in range(TTS_RETRY_ATTEMPTS):
        try:
            communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
            await communicate.save(str(output))
            if not output.is_file() or output.stat().st_size == 0:
                raise RuntimeError("The TTS provider returned an empty audio segment.")
            return
        except Exception as exc:
            last_error = exc
            output.unlink(missing_ok=True)
            if attempt + 1 < TTS_RETRY_ATTEMPTS:
                delay = TTS_RETRY_BASE_DELAY_SECONDS * (2 ** attempt)
                print(
                    f"TTS attempt {attempt + 1}/{TTS_RETRY_ATTEMPTS} failed "
                    f"({type(exc).__name__}: {exc}); retrying in {delay}s.",
                    flush=True,
                )
                await asyncio.sleep(delay)
    raise RuntimeError(
        f"An audio segment failed after {TTS_RETRY_ATTEMPTS} attempts."
    ) from last_error


async def synthesize_segments(
    segments: list[tuple[str, Path]],
    voice: str,
    rate: str,
    max_concurrency: int = MAX_CONCURRENT_SEGMENTS,
    synthesize_fn: Callable[[str, str, str, Path], Awaitable[None]] | None = None,
) -> list[Path]:
    """Synthesize independent text segments concurrently, preserving source order."""
    if not segments:
        return []
    concurrency = max(1, min(MAX_CONCURRENT_SEGMENTS, int(max_concurrency)))
    semaphore = asyncio.Semaphore(concurrency)
    synthesize = synthesize_fn or synthesize_chunk

    async def run_one(text: str, destination: Path) -> None:
        async with semaphore:
            await synthesize(text, voice, rate, destination)

    # asyncio.gather returns results in input order, not completion order.
    await asyncio.gather(*(run_one(text, path) for text, path in segments))
    return [path for _text, path in segments]


def merge_mp3(parts: list[Path], output: Path, work_dir: Path) -> None:
    """Join MP3 segments in the exact order supplied using ffmpeg's concat demuxer."""
    if not parts:
        raise RuntimeError("No synthesized audio segments are available to merge.")
    concat_list = work_dir / "audiobook-concat.txt"
    lines = []
    for part in parts:
        escaped = str(part.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    concat_list.write_text("\n".join(lines), encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", str(output),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("ffmpeg did not produce a valid audiobook file.")


async def create_audio(
    payload: dict[str, Any],
    output_dir: Path,
    max_chars: int = MAX_SEGMENT_CHARACTERS,
) -> dict[str, Any]:
    """Legacy single-run path, retaining in-process concurrency for local testing."""
    text = payload["text"]
    voice = normalize_voice(payload.get("voice"))
    rate = rate_string(float(payload.get("rate", 1.0)))

    chapter_manifest, segment_texts = build_audio_plan(text, max_chars=max_chars)
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="sanh-audio-") as temp_name:
        temp_root = Path(temp_name)
        segment_jobs: list[tuple[str, Path]] = []
        for index, chunk in enumerate(segment_texts, start=1):
            segment_jobs.append((chunk, temp_root / f"segment_{index:06d}.mp3"))

        ordered_paths = await synthesize_segments(
            segment_jobs,
            voice,
            rate,
            max_concurrency=MAX_CONCURRENT_SEGMENTS,
        )
        audiobook_path = output_dir / "audiobook.mp3"
        merge_mp3(ordered_paths, audiobook_path, temp_root)

    manifest = {
        "audio_file": "audiobook.mp3",
        "voice": voice,
        "rate": rate,
        "parallel_segments": MAX_CONCURRENT_SEGMENTS,
        "segment_character_limit": max_chars,
        "total_segments": len(segment_texts),
        "chapters": chapter_manifest,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "chapters": len(chapter_manifest),
        "segments": len(segment_texts),
        "parallel_segments": MAX_CONCURRENT_SEGMENTS,
        "segment_character_limit": max_chars,
        "voice": voice,
        "rate": rate,
    }


async def create_audio_shard(
    payload: dict[str, Any],
    output_dir: Path,
    shard_index: int,
    shard_count: int = MAX_CONCURRENT_SEGMENTS,
) -> dict[str, Any]:
    """Synthesize this worker's share and package plain MP3 segments in a ZIP."""
    if shard_count != MAX_CONCURRENT_SEGMENTS:
        raise RuntimeError(f"Exactly {MAX_CONCURRENT_SEGMENTS} worker shards are required.")
    if not 0 <= shard_index < shard_count:
        raise RuntimeError("Invalid audio shard index.")

    voice = normalize_voice(payload.get("voice"))
    rate = rate_string(float(payload.get("rate", 1.0)))
    chapters, segment_texts = build_audio_plan(payload["text"])
    assigned = [
        (index, chunk)
        for index, chunk in enumerate(segment_texts, start=1)
        if (index - 1) % shard_count == shard_index
    ]

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"sanh-audio-shard-{shard_index}-") as temp_name:
        temp_root = Path(temp_name)
        for index, chunk in assigned:
            destination = temp_root / f"segment_{index:06d}.mp3"
            await synthesize_chunk(chunk, voice, rate, destination)

        partial_manifest = {
            "voice": voice,
            "rate": rate,
            "parallel_segments": shard_count,
            "segment_character_limit": MAX_SEGMENT_CHARACTERS,
            "total_segments": len(segment_texts),
            "chapters": chapters,
            "shard_index": shard_index,
            "shard_count": shard_count,
            "assigned_indices": [index for index, _chunk in assigned],
        }
        (temp_root / "partial-manifest.json").write_text(
            json.dumps(partial_manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        partial_zip = output_dir / f"partial-{shard_index}.zip"
        with zipfile.ZipFile(
            partial_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
        ) as archive:
            for path in sorted(temp_root.iterdir()):
                if path.is_file():
                    archive.write(path, arcname=path.name)

    return {
        "shard_index": shard_index,
        "shard_count": shard_count,
        "assigned_segments": len(assigned),
        "total_segments": len(segment_texts),
    }


async def create_audio_segment(
    payload: dict[str, Any],
    output_dir: Path,
    segment_index: int,
) -> dict[str, Any]:
    """Synthesize a voice-specific group of whole chapters as one ordinary MP3."""
    voice = normalize_voice(payload.get("voice"))
    rate = rate_string(float(payload.get("rate", 1.0)))

    group_size = chapters_per_group_for_voice(voice)
    _chapters, chapter_texts = build_group_audio_plan(payload["text"], group_size)
    if segment_index < 1 or segment_index > len(chapter_texts):
        raise RuntimeError(
            f"Group index {segment_index} is outside 1..{len(chapter_texts)}."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"tts {segment_index:03d}-{len(chapter_texts):03d}.mp3"
    await synthesize_chunk(chapter_texts[segment_index - 1], voice, rate, destination)
    return {
        "segment_index": segment_index,
        "total_segments": len(chapter_texts),
        "characters": len(chapter_texts[segment_index - 1]),
        "file": destination.name,
    }


def merge_audio_segments(
    payload: dict[str, Any],
    segments_dir: Path,
    output_dir: Path,
    max_parallel: int = DEFAULT_MAX_PARALLEL_JOBS,
    output_name: str = "au1.mp3",
) -> dict[str, Any]:
    """Merge one MP3 per chapter group into one ordered auN.mp3 audiobook."""
    voice = normalize_voice(payload.get("voice"))
    rate = rate_string(float(payload.get("rate", 1.0)))
    if max_parallel not in {1, 2, 3, 4, 6, 8, 10, 20, 30, 50}:
        raise RuntimeError("max_parallel must be one of: 1, 2, 3, 4, 6, 8, 10, 20, 30, 50.")
    if not re.fullmatch(r"au[1-9][0-9]*\.mp3", output_name):
        raise RuntimeError("output_name must use the au1.mp3, au2.mp3, ... naming format.")

    group_size = chapters_per_group_for_voice(voice)
    chapter_manifest, chapter_texts = build_group_audio_plan(payload["text"], group_size)
    expected_indices = list(range(1, len(chapter_texts) + 1))
    actual_files = {
        path.name for path in segments_dir.glob("tts *.mp3") if path.is_file()
    }
    expected_files = {
        f"tts {index:03d}-{len(chapter_texts):03d}.mp3"
        for index in expected_indices
    }
    if actual_files != expected_files:
        missing = sorted(expected_files - actual_files)
        extra = sorted(actual_files - expected_files)
        raise RuntimeError(
            f"Chapter group artifacts are incomplete (missing={len(missing)}, unexpected={len(extra)})."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sanh-audio-merge-") as temp_name:
        temp_root = Path(temp_name)
        ordered_paths: list[Path] = []
        for index in expected_indices:
            source = segments_dir / f"tts {index:03d}-{len(chapter_texts):03d}.mp3"
            destination = temp_root / f"group_{index:06d}.mp3"
            destination.write_bytes(source.read_bytes())
            ordered_paths.append(destination)

        audiobook = output_dir / output_name
        merge_mp3(ordered_paths, audiobook, temp_root)

    manifest = {
        "audio_file": output_name,
        "voice": voice,
        "rate": rate,
        "parallel_chapters": max_parallel,  # Legacy metadata key
        "parallel_groups": max_parallel,
        "segments_per_chapter": 1,  # Each chapter belongs to one (possibly shared) segment
        "chapters_per_group": group_size,
        "total_chapters": len(chapter_manifest),
        "total_segments": len(chapter_texts),
        "chapters": chapter_manifest,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "segments": len(chapter_texts),
        "chapters": len(chapter_manifest),
        "parallel_chapters": max_parallel,
        "voice": voice,
        "rate": rate,
        "audio_file": output_name,
    }


def merge_audio_shards(partials_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Merge four ZIP packages containing ordinary MP3 segments."""
    partial_archives = sorted(partials_dir.glob("partial-*.zip"))
    if len(partial_archives) != MAX_CONCURRENT_SEGMENTS:
        raise RuntimeError(
            f"Expected {MAX_CONCURRENT_SEGMENTS} segment ZIP artifacts; "
            f"found {len(partial_archives)}."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sanh-audio-merge-") as temp_name:
        temp_root = Path(temp_name)
        segment_root = temp_root / "segments"
        segment_root.mkdir()
        reference_manifest: dict[str, Any] | None = None
        found_indices: set[int] = set()

        for partial_archive in partial_archives:
            try:
                with zipfile.ZipFile(partial_archive) as archive:
                    manifest = json.loads(archive.read("partial-manifest.json").decode("utf-8"))
                    if reference_manifest is None:
                        reference_manifest = manifest
                    else:
                        for field in (
                            "voice", "rate", "parallel_segments",
                            "segment_character_limit", "total_segments",
                            "chapters", "shard_count",
                        ):
                            if manifest.get(field) != reference_manifest.get(field):
                                raise RuntimeError("Audio shard metadata does not match.")
                    for index in manifest.get("assigned_indices", []):
                        index = int(index)
                        if index in found_indices:
                            raise RuntimeError("Duplicate audio segment received from matrix workers.")
                        name = f"segment_{index:06d}.mp3"
                        if name not in archive.namelist():
                            raise RuntimeError(f"Audio shard is missing segment {index}.")
                        (segment_root / name).write_bytes(archive.read(name))
                        found_indices.add(index)
            except (zipfile.BadZipFile, KeyError, ValueError, TypeError) as exc:
                raise RuntimeError(f"Invalid audio segment archive: {partial_archive.name}") from exc

        if reference_manifest is None:
            raise RuntimeError("No audio shard metadata was received.")
        total_segments = int(reference_manifest.get("total_segments", 0))
        expected = set(range(1, total_segments + 1))
        if found_indices != expected:
            missing = len(expected - found_indices)
            extra = len(found_indices - expected)
            raise RuntimeError(
                f"Audio shards are incomplete (missing={missing}, unexpected={extra})."
            )

        ordered_paths = [
            segment_root / f"segment_{index:06d}.mp3"
            for index in range(1, total_segments + 1)
        ]
        audiobook = output_dir / "audiobook.mp3"
        merge_mp3(ordered_paths, audiobook, temp_root)
        final_manifest = {
            "audio_file": "audiobook.mp3",
            "voice": reference_manifest["voice"],
            "rate": reference_manifest["rate"],
            "parallel_segments": MAX_CONCURRENT_SEGMENTS,
            "segment_character_limit": MAX_SEGMENT_CHARACTERS,
            "total_segments": total_segments,
            "chapters": reference_manifest["chapters"],
        }
        (output_dir / "manifest.json").write_text(
            json.dumps(final_manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return {
        "segments": total_segments,
        "parallel_workers": MAX_CONCURRENT_SEGMENTS,
        "voice": final_manifest["voice"],
        "rate": final_manifest["rate"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--shard-index", type=int)
    parser.add_argument("--shard-count", type=int, default=MAX_CONCURRENT_SEGMENTS)
    parser.add_argument("--merge-partials", type=Path)
    parser.add_argument("--prepare-matrix", action="store_true")
    parser.add_argument("--segment-index", type=int)
    parser.add_argument("--merge-segments", type=Path)
    parser.add_argument("--segment-limit", type=int, default=MAX_SEGMENT_CHARACTERS)
    parser.add_argument("--max-parallel", type=int, choices=(1, 2, 3, 4, 6, 8, 10, 20, 30, 50), default=DEFAULT_MAX_PARALLEL_JOBS)
    parser.add_argument("--output-name", default="au1.mp3")
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)

    if args.merge_partials is not None:
        summary = merge_audio_shards(args.merge_partials, args.output)
        print(
            "Audio merge completed: "
            f"{summary['segments']} segment(s), "
            f"{summary['parallel_workers']} parallel worker(s)."
        )
        return

    if args.payload is None:
        parser.error("--payload is required for matrix preparation, segment synthesis, and audiobook merge.")

    payload = read_payload(args.payload)
    expected_job_id = os.environ.get("JOB_ID", "")
    if expected_job_id and payload.get("job_id") != expected_job_id:
        raise RuntimeError("Job ID mismatch.")

    if args.prepare_matrix:
        if payload.get("voice") == CUSTOM_VIENEU_VOICE:
            load_custom_vieneu_voice()
        elif payload.get("voice") == VIENEU_VOICE:
            load_custom_vieneu_voice(NGOC_HUYEN_VIENEU_PRESET)
        output_path = os.environ.get("GITHUB_OUTPUT")
        group_size = chapters_per_group_for_voice(payload.get("voice"))
        summary = write_segment_matrix_outputs(payload["text"], output_path, group_size)
        print(
            f"Prepared {summary['segment_count']} visible TTS group job(s) "
            f"(up to {group_size} chapters per MP3)."
        )
        return

    if args.segment_index is not None:
        summary = asyncio.run(
            create_audio_segment(
                payload, args.output, args.segment_index
            )
        )
        print(
            f"TTS {summary['segment_index']:03d}/{summary['total_segments']:03d} "
            f"saved as {summary['file']} "
            f"({summary['characters']} characters)."
        )
        return

    if args.merge_segments is not None:
        summary = merge_audio_segments(
            payload, args.merge_segments, args.output,
            args.max_parallel, args.output_name
        )
        print(
            f"Merged {summary['segments']} segment(s) into {summary['audio_file']}."
        )
        return

    if args.shard_index is not None:
        summary = asyncio.run(
            create_audio_shard(
                payload, args.output, args.shard_index, args.shard_count
            )
        )
        print(
            f"Audio shard {summary['shard_index'] + 1}/{summary['shard_count']} completed: "
            f"{summary['assigned_segments']} of {summary['total_segments']} segment(s)."
        )
        return

    summary = asyncio.run(create_audio(payload, args.output, max_chars=args.segment_limit))
    print(
        "Audio generation completed: "
        f"{summary['chapters']} chapter(s), "
        f"{summary['segments']} segment(s), "
        f"up to {summary['parallel_segments']} concurrent TTS requests."
    )

if __name__ == "__main__":
    main()

