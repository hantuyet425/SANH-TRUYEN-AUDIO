import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from worker import run_job

SOURCE = 'Lời mở đầu.\n\nChương 1: Đầu\nNội dung một.\n\nChương 2: Giữa\nNội dung hai.\n\nChương 3: Cuối\nNội dung ba.'
EDGES = ('vi-VN-NamMinhNeural', 'vi-VN-HoaiMyNeural')

class VoiceGroupingTests(unittest.TestCase):
    def test_voice_policy_preserves_other_cloud_voices(self):
        for voice in EDGES:
            self.assertEqual(run_job.chapters_per_group_for_voice(voice), 1)
        for voice in (run_job.PIPER_VOICE,):
            self.assertEqual(run_job.chapters_per_group_for_voice(voice), 2)

    def test_removed_voices_are_rejected_before_job_preparation(self):
        for voice in ('vieneu-ngochuyen', 'vieneu-ngochuyen-v2', 'vieneu-giong-rieng', 'korvatts', 'piper-truyendocviet', 'vieneu-truyendocviet'):
            with self.subTest(voice=voice), self.assertRaises(RuntimeError):
                run_job.normalize_voice(voice)

    def test_prepare_synthesis_and_merge_use_same_single_chapter_groups(self):
        for voice in EDGES:
            with self.subTest(voice=voice), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                payload = {'text': SOURCE, 'voice': voice, 'rate': 1.25, 'chapters_per_group': 2}
                path = root / 'payload.json'
                path.write_text(json.dumps(payload), encoding='utf-8')
                gh_output = root / 'github-output'
                with patch.object(sys, 'argv', ['run_job', '--payload', str(path), '--output', str(root / 'prepared'), '--prepare-matrix']), patch.dict(os.environ, {'GITHUB_OUTPUT': str(gh_output), 'JOB_ID': ''}), contextlib.redirect_stdout(io.StringIO()):
                    run_job.main()
                outputs = dict(line.split('=', 1) for line in gh_output.read_text().splitlines())
                self.assertEqual(outputs['segment_count'], '3')
                self.assertEqual([g['segment_index'] for g in json.loads(outputs['segment_matrix'])['include']], [1, 2, 3])
                spoken = []
                async def synthesize(text, actual_voice, rate, destination):
                    self.assertEqual(actual_voice, voice)
                    spoken.append(text)
                    destination.write_bytes(text.encode('utf-8'))
                segments = root / 'segments'
                with patch.object(run_job, 'synthesize_chunk', side_effect=synthesize):
                    for index in range(1, 4):
                        summary = asyncio.run(run_job.create_audio_segment(payload, segments, index))
                        self.assertEqual(summary['total_segments'], 3)
                self.assertEqual(spoken, ['Lời mở đầu.\n\nChương 1: Đầu. Nội dung một.', 'Chương 2: Giữa. Nội dung hai.', 'Chương 3: Cuối. Nội dung ba.'])
                def merge(parts, output, work):
                    output.write_bytes(b'|'.join(p.read_bytes() for p in parts))
                with patch.object(run_job, 'merge_mp3', side_effect=merge):
                    run_job.merge_audio_segments(payload, segments, root / 'result')
                manifest = json.loads((root / 'result/manifest.json').read_text(encoding='utf-8'))
                self.assertEqual(manifest['chapters_per_group'], 1)
                self.assertEqual([c['first_segment'] for c in manifest['chapters']], [1, 2, 3])
                self.assertEqual((root / 'result/au1.mp3').read_bytes(), '|'.join(spoken).encode('utf-8'))

    def test_single_chapter_matrix_limit(self):
        source = '\n\n'.join(f'Chương {i}: Tên\nNội dung.' for i in range(1, 258))
        with self.assertRaisesRegex(RuntimeError, 'at most 256 matrix jobs'):
            run_job.build_segment_matrix(source, 1)
        self.assertEqual(len(run_job.build_segment_matrix(source.rsplit('\n\n', 1)[0], 1)['include']), 256)

