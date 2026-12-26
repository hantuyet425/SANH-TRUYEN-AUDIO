"""Create two Edge audiobook samples with the same original text and unchanged voice/rate."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from worker import run_job as worker

PARAGRAPH = (
    "Buổi sáng, những tia nắng đầu tiên len qua hàng cây bên bờ hồ. "
    "Minh mở cửa, nhìn về phía ngọn đồi và nghe tiếng chim hót. "
    "Hôm nay, cậu sẽ cùng người bạn thân đi tìm một quyển sách cũ. "
    "Cô bé hỏi: “Chúng ta có nên mang theo một chiếc đèn không?” "
    "Minh mỉm cười và đáp: “Đương nhiên rồi, hãy chuẩn bị thật cẩn thận.” "
    "Hai người bước chậm trên con đường nhỏ, vừa đi vừa kể chuyện. "
    "Ở cuối đường, một bà cụ đang tưới hoa và vẫy tay chào họ. "
)
TEXT = "Chương 1: Con đường bên hồ\n" + "\n".join(
    f"Phần thứ {i + 1}. {PARAGRAPH}" for i in range(8)
) + "\n\nChương 2: Trở về\nCuối cùng, họ trở về nhà an toàn. Câu chuyện đến đây là kết thúc."


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--voice', choices=sorted(worker.EDGE_VOICES), required=True)
    parser.add_argument('--mode', choices=['before', 'after'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    payload = {'text': TEXT, 'voice': args.voice, 'rate': 1.2}
    _, chapters = worker.build_group_audio_plan(TEXT, 1)
    assert len(chapters) == 2 and len(worker.split_edge_requests(chapters[0])) > 1
    groups = args.output / 'groups'
    groups.mkdir(parents=True, exist_ok=True)
    times = []
    start = time.monotonic()
    for index, chapter in enumerate(chapters, 1):
        tick = time.monotonic()
        if args.mode == 'before':
            await worker.synthesize_chunk(chapter, args.voice, worker.rate_string(1.2),
                                          groups / f'tts {index:03d}-{len(chapters):03d}.mp3')
        else:
            await worker.create_audio_segment(payload, groups, index)
        times.append(round(time.monotonic() - tick, 2))
    worker.merge_audio_segments(payload, groups, args.output)
    mp3 = args.output / 'au1.mp3'
    duration = worker.validate_edge_mp3(mp3)
    if shutil.which('ffprobe'):
        probe = json.loads(subprocess.check_output(
            ['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
             'stream=codec_name,sample_rate,channels,bit_rate', '-of', 'json', str(mp3)],
            text=True,
        ))['streams'][0]
    else:
        # imageio-ffmpeg provides ffmpeg, not ffprobe; inspect stream metadata without re-encoding.
        info = subprocess.run(
            ['ffmpeg', '-hide_banner', '-i', str(mp3), '-map', '0:a:0',
             '-c:a', 'copy', '-f', 'null', '-'],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ).stderr
        match = re.search(r'Audio: ([^,]+), (\d+) Hz, ([^,\r\n]+), [^,\r\n]+(?:, (\d+) kb/s)?', info)
        if not match:
            raise RuntimeError('Could not read MP3 audio stream metadata.')
        codec, sample_rate, layout, bitrate = match.groups()
        probe = {'codec_name': codec, 'sample_rate': sample_rate,
                 'channels': {'mono': 1, 'stereo': 2}.get(layout),
                 'bit_rate': str(int(bitrate) * 1000) if bitrate else None}
    result = {'voice': args.voice, 'mode': args.mode,
              'characters': sum(map(len, chapters)), 'chapter_seconds': times,
              'elapsed_seconds': round(time.monotonic() - start, 2),
              'decoded_audio_seconds': round(duration, 2), 'stream': probe,
              'groups': len(chapters)}
    print('EDGE_BENCHMARK_RESULT ' + json.dumps(result, ensure_ascii=False), flush=True)
    (args.output / 'benchmark.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


if __name__ == '__main__':
    asyncio.run(main())
