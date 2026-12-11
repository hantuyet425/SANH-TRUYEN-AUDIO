import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from worker import run_job


class CustomVoiceTests(unittest.TestCase):
    def test_legacy_payload_uses_new_voice_and_installs_vieneu(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'payload.json'
            path.write_text(json.dumps({'text': 'Xin chào.', 'voice': 'vieneu-ngochuyen', 'rate': 1.2}), encoding='utf-8')
            payload = run_job.read_payload(path)
        self.assertEqual(payload['voice'], run_job.VIENEU_VOICE)
        self.assertEqual(payload['rate'], 1.2)
        self.assertEqual(run_job.voice_runtime_flags(payload['voice']),
                         {'piper': False, 'vieneu': True, 'custom_vieneu': False})
        self.assertEqual(run_job.voice_runtime_flags('vieneu-ngochuyen'),
                         run_job.voice_runtime_flags(run_job.VIENEU_VOICE))

    def test_legacy_voice_routes_to_replacement_without_old_model(self):
        with patch.object(run_job, 'synthesize_vieneu') as synthesize:
            asyncio.run(run_job.synthesize_chunk('Xin chào.', 'vieneu-ngochuyen', '+20%', Path('test.mp3')))
        synthesize.assert_called_once_with('Xin chào.', '+20%', Path('test.mp3'))

    def test_legacy_two_chapter_job_reaches_the_new_backend(self):
        async def synthesize(text, voice, rate, destination):
            self.assertEqual(voice, run_job.VIENEU_VOICE)
            destination.write_bytes(b'test-audio')
        payload = {'text': 'Chương 1: Đầu\nXin chào.\n\nChương 2: Sau\nTạm biệt.',
                   'voice': 'vieneu-ngochuyen', 'rate': 1.2}
        with tempfile.TemporaryDirectory() as tmp, patch.object(run_job, 'synthesize_chunk', side_effect=synthesize):
            result = asyncio.run(run_job.create_audio_segment(payload, Path(tmp), 1))
            self.assertTrue((Path(tmp) / result['file']).is_file())

    def test_unknown_voice_fails_during_payload_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'payload.json'
            path.write_text(json.dumps({'text': 'Xin chào.', 'voice': 'unknown-voice'}), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'unknown-voice'):
                run_job.read_payload(path)

    def test_existing_piper_and_edge_runtime_flags_are_unchanged(self):
        self.assertEqual(run_job.voice_runtime_flags('piper-ngochuyen'),
                         {'piper': True, 'vieneu': False, 'custom_vieneu': False})
        self.assertFalse(any(run_job.voice_runtime_flags('vi-VN-NamMinhNeural').values()))
        self.assertEqual(run_job.normalize_voice(None), 'vi-VN-NamMinhNeural')

    def test_committed_preset_is_usable(self):
        voice = run_job.load_custom_vieneu_voice()
        self.assertEqual(len(voice['speaker_emb']), 192)
        self.assertTrue(voice['codes'])
        self.assertTrue(all(len(row) == 16 for row in voice['codes']))

    def test_missing_preset_fails_without_builtin_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, 'preset'):
                run_job.load_custom_vieneu_voice(Path(tmp) / 'missing.json')

    def test_rejects_broken_voice_embeddings_and_codes(self):
        base = json.loads(run_job.CUSTOM_VIENEU_PRESET.read_text(encoding='utf-8'))
        changes = [
            ('speaker_emb', [0.0] * 192),
            ('speaker_emb', [float('nan')] * 192),
            ('speaker_emb', [0.1] * 191),
            ('codes', [[1024] * 16]),
            ('codes', [[1.5] * 16]),
            ('codes', [[1] * 15]),
            ('codes', []),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'voice.json'
            for key, value in changes:
                with self.subTest(field=key, value=str(value)[:20]):
                    data = json.loads(json.dumps(base))
                    data['voice'][key] = value
                    path.write_text(json.dumps(data), encoding='utf-8')
                    with self.assertRaises(RuntimeError):
                        run_job.load_custom_vieneu_voice(path)

    def test_custom_voice_routes_to_enrolled_backend(self):
        out = Path('test.mp3')
        with patch.object(run_job, 'synthesize_vieneu') as synthesize:
            asyncio.run(run_job.synthesize_chunk('Sherlock Holmes. Xin chào!', run_job.CUSTOM_VIENEU_VOICE, '+0%', out))
        synthesize.assert_called_once_with('Sherlock Holmes. Xin chào!', '+0%', out, custom_voice=True)

    def test_new_ngoc_huyen_routes_to_replacement_backend(self):
        out = Path('test.mp3')
        with patch.object(run_job, 'synthesize_vieneu') as synthesize:
            asyncio.run(run_job.synthesize_chunk('Xin chào.', run_job.VIENEU_VOICE, '+15%', out))
        synthesize.assert_called_once_with('Xin chào.', '+15%', out)

    def test_replacement_preset_is_valid(self):
        voice = run_job.load_custom_vieneu_voice(run_job.NGOC_HUYEN_VIENEU_PRESET)
        self.assertEqual(len(voice['speaker_emb']), 192)
        self.assertTrue(all(len(row) == 16 for row in voice['codes']))

    def test_old_vieneu_id_is_removed_and_piper_id_is_retained(self):
        self.assertNotIn('vieneu-ngochuyen', run_job.SUPPORTED_VOICES)
        self.assertIn('vieneu-ngochuyen-v2', run_job.SUPPORTED_VOICES)
        self.assertIn('piper-ngochuyen', run_job.SUPPORTED_VOICES)

    def test_invalid_preset_stops_before_loading_tts(self):
        with patch.object(run_job, 'load_custom_vieneu_voice', side_effect=RuntimeError('bad preset')):
            with self.assertRaisesRegex(RuntimeError, 'bad preset'):
                run_job.synthesize_vieneu('Xin chào.', '+0%', Path('never-created.mp3'), custom_voice=True)


if __name__ == '__main__':
    unittest.main()
