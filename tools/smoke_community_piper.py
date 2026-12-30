"""Synthesize a small original audiobook with each selected community voice."""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import time

from tools.prepare_piper_model import ensure_model
from worker.run_job import create_audio_segment, merge_audio_segments

TEXT = """Chương 1: Buổi sáng ở thị trấn
Ánh nắng đầu ngày len qua khung cửa sổ. Một người lữ khách dừng chân bên dòng suối, lắng nghe tiếng nước chảy róc rách. Cậu mỉm cười và nói: Hôm nay, nhất định chúng ta sẽ tìm thấy con đường.

Chương 2: Người bạn cũ
Cô gái bước ra khỏi ngôi nhà, tay cầm một chiếc đèn nhỏ. Cô hỏi: Anh đã chuẩn bị xong chưa? Chúng ta sẽ lên đường trước khi mặt trời lặn.

Chương 3: Đến nơi
Sau một chuyến đi dài, hai người cuối cùng cũng nhìn thấy ngôi làng bên sườn núi. Họ thở phào nhẹ nhõm. Một hành trình mới sắp bắt đầu."""

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, choices=["piper-hoaimy", "piper-namminh"])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ensure_model(Path("models"), verify_only=True, voice=args.voice)
    payload = {"voice": args.voice, "rate": 1.25, "text": TEXT}
    start = time.monotonic()
    for index in (1, 2):
        asyncio.run(create_audio_segment(payload, args.output / "segments", index))
    manifest = merge_audio_segments(payload, args.output / "segments", args.output)
    assert manifest["audio_file"] == "au1.m4a"
    audio = args.output / manifest["audio_file"]
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", str(audio),
                                   "-f", "s16le", "-ac", "1", "-ar", "22050", "-"])
    duration = len(raw) / (22050 * 2)
    assert duration > 5 and audio.stat().st_size > 128
    assert len(list((args.output / "segments").glob("tts *.m4a"))) == 2
    # Validate both group files as well as the final ordered M4A.
    print("PIPER_COMMUNITY_SMOKE " + json.dumps({
        "voice": args.voice, "groups": 2, "chapters": 3, "duration_seconds": round(duration, 2),
        "elapsed_seconds": round(time.monotonic() - start, 2), "output_bytes": audio.stat().st_size,
    }), flush=True)

if __name__ == "__main__":
    main()
