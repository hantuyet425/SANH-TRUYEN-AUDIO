import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.prepare_piper_model import model_selection
from worker import run_job as worker


class CommunityPiperTests(unittest.TestCase):
    def test_each_voice_selects_its_exact_model(self):
        for key, filename in {"piper-hoaimy": "hoaimy.onnx", "piper-namminh": "namminh.onnx"}.items():
            self.assertEqual(worker.normalize_voice(key), key)
            self.assertEqual(worker.voice_runtime_flags(key), {"piper": True})
            self.assertEqual(worker.chapters_per_group_for_voice(key), 2)
            base, files = model_selection(key)
            self.assertIn("congchualong/piper-voices/resolve/f792c6a4", base)
            self.assertEqual(set(files), {filename, filename + ".json"})
            self.assertTrue(all(len(digest) == 64 for digest in files.values()))
            with patch.object(worker, "synthesize_piper") as piper, patch.object(worker.edge_tts, "Communicate") as edge:
                asyncio.run(worker.synthesize_chunk("Xin chào.", key, "+25%", Path("test.mp3")))
                piper.assert_called_once_with("Xin chào.", "+25%", Path("test.mp3"),
                                              model_path=Path("models") / filename)
                edge.assert_not_called()

    def test_existing_routes_are_preserved(self):
        base, files = model_selection(worker.PIPER_VOICE)
        self.assertIn("nmh19xx/mhtools-piper-voices", base)
        self.assertEqual(set(files), {"ngochuyennew.onnx", "ngochuyennew.onnx.json"})
        with patch.object(worker, "synthesize_piper") as piper:
            asyncio.run(worker.synthesize_chunk("Xin chào.", worker.PIPER_VOICE, "+25%", Path("test.mp3")))
            piper.assert_called_once_with("Xin chào.", "+25%", Path("test.mp3"))
        for voice in worker.EDGE_VOICES:
            self.assertEqual(worker.voice_runtime_flags(voice), {"piper": False})
            self.assertEqual(worker.chapters_per_group_for_voice(voice), 1)
