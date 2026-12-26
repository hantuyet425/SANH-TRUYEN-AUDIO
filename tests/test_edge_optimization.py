import asyncio
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from worker import run_job as worker


class EdgeOptimizationTests(unittest.IsolatedAsyncioTestCase):
    def test_split_preserves_all_characters_and_boundaries(self):
        text = ('Đêm nay, trời rất lạnh! “Mọi chuyện vẫn ổn.” & <nhà>\n' * 120) + ' … '
        parts = worker.split_edge_requests(text)
        self.assertGreater(len(parts), 1)
        self.assertEqual(''.join(parts), text)
        self.assertTrue(all(worker._contains_spoken_content(p) for p in parts))
        self.assertTrue(all(len(worker.escape(p).encode('utf-8')) <= worker.EDGE_REQUEST_BYTES
                            for p in parts))
        self.assertTrue(all(p[-1].isspace() for p in parts[:-1]))
        for unusual in ('a' * 7000, '...' * 2000 + ' Có tiếng nói.', 'Tiếng nói. ' + '.' * 5000):
            self.assertEqual(''.join(worker.split_edge_requests(unusual)), unusual)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires ffmpeg')
    async def test_two_in_flight_retry_only_failed_part_and_ordered_mp3(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / 'sample.mp3'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            'sine=frequency=440:duration=0.5:sample_rate=24000',
                            '-c:a', 'libmp3lame', '-b:a', '48k', str(sample)], check=True)
            for voice in sorted(worker.EDGE_VOICES):
                text = ''.join(f'Đoạn thứ {i}. ' + 'Câu chuyện trong khu rừng. ' * 70 for i in range(5))
                parts = worker.split_edge_requests(text)
                attempts = Counter()
                active = peak = 0
                seen_order = []
                original_merge = worker.merge_mp3

                class FakeCommunicate:
                    def __init__(self, text, *, voice, rate):
                        self.text = text
                        self.voice = voice
                        self.rate = rate

                    async def save(self, path):
                        nonlocal active, peak
                        self_test.assertEqual(self.voice, voice)
                        self_test.assertEqual(self.rate, '+25%')
                        attempts[self.text] += 1
                        active += 1
                        peak = max(peak, active)
                        try:
                            await asyncio.sleep(0.01 if self.text == parts[0] else 0)
                            if self.text == parts[1] and attempts[self.text] == 1:
                                Path(path).write_bytes(b'broken MP3')
                                return
                            shutil.copyfile(sample, path)
                        finally:
                            active -= 1

                def merge(paths, destination, directory):
                    seen_order.extend(p.name for p in paths)
                    original_merge(paths, destination, directory)

                self_test = self
                output = root / f'{voice}.mp3'
                with patch.object(worker.edge_tts, 'Communicate', FakeCommunicate), \
                     patch.object(worker, 'TTS_RETRY_BASE_DELAY_SECONDS', 0), \
                     patch.object(worker, 'merge_mp3', side_effect=merge):
                    await worker.synthesize_edge_chapter(text, voice, '+25%', output)
                self.assertEqual(peak, 2)
                self.assertEqual(seen_order, [f'part-{i:06d}.mp3' for i in range(1, len(parts) + 1)])
                self.assertEqual(attempts, Counter({p: 2 if p == parts[1] else 1 for p in parts}))
                self.assertGreater(worker.validate_edge_mp3(output), 0)

    async def test_failure_never_publishes_incomplete_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'chapter.mp3'
            with patch.object(worker, 'synthesize_chunk', new=AsyncMock(side_effect=RuntimeError('failed'))):
                with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                    await worker.synthesize_edge_chapter('Câu chuyện. ' * 800, 'vi-VN-HoaiMyNeural', '+0%', output)
            self.assertFalse(output.exists())

    async def test_piper_never_enters_edge_optimization(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(worker, 'synthesize_edge_chapter', new=AsyncMock()) as edge, \
                 patch.object(worker, 'synthesize_chunk', new=AsyncMock()) as old:
                await worker.create_audio_segment({'text': 'Chương 1\n' + 'Câu chuyện. ' * 800,
                                                   'voice': worker.PIPER_VOICE}, Path(tmp), 1)
            edge.assert_not_awaited()
            old.assert_awaited_once()
