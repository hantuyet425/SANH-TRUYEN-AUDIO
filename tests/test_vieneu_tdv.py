import asyncio
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from worker import run_job
from worker import vieneu_tdv as tdv


def fake_profile():
    # Synthetic test data; no actual voice embedding or reference codes.
    inner = {"speaker_emb": [1.0] + [0.0]*191, "codes": [[1]*16 for _ in range(90)]}
    raw = json.dumps({"default_voice": tdv.PROFILE_ID, "presets": {tdv.PROFILE_ID: inner}})
    checksum = hashlib.sha256(json.dumps(inner, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return raw, checksum


class VieNeuTests(unittest.TestCase):
    def test_voice_flags_and_grouping_do_not_change_old_voices(self):
        for voice, group, flags in (
            ("vi-VN-NamMinhNeural", 1, {"piper": False, "vieneu": False}),
            ("vi-VN-HoaiMyNeural", 1, {"piper": False, "vieneu": False}),
            ("piper-ngochuyen", 2, {"piper": True, "vieneu": False}),
            ("vieneu-truyendocviet", 2, {"piper": False, "vieneu": True}),
        ):
            self.assertEqual(run_job.chapters_per_group_for_voice(voice), group)
            self.assertEqual(run_job.voice_runtime_flags(voice), flags)
        self.assertEqual(run_job.normalize_voice(None), "vi-VN-NamMinhNeural")
        with self.assertRaises(RuntimeError):
            run_job.normalize_voice("vieneu-ngochuyen")

    def test_profile_validation_fails_closed(self):
        for invalid in ("", "not JSON", "{}", "null", "[]"):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                tdv.load_profile(invalid)
        raw, checksum = fake_profile()
        with self.assertRaisesRegex(RuntimeError, "không khớp"):
            tdv.load_profile(raw)
        with patch.object(tdv, "PROFILE_SHA256", checksum):
            self.assertEqual(len(tdv.load_profile(raw)["speaker_emb"]), 192)
        with patch.dict(os.environ, {tdv.PROFILE_ENV: ""}), patch.object(tdv, "get_engine") as engine:
            with self.assertRaises(RuntimeError):
                tdv.synthesize_vieneu("Xin chào.", "+0%", Path("unused.mp3"))
            engine.assert_not_called()

    def test_routing_calls_only_new_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"result.mp3"
            with patch.object(tdv, "synthesize_vieneu") as new, patch.object(run_job, "synthesize_piper") as piper, patch.object(run_job.edge_tts, "Communicate") as edge:
                asyncio.run(run_job.synthesize_chunk("Xin chào", run_job.VIENEU_TDV_VOICE, "+0%", out))
                new.assert_called_once_with("Xin chào", "+0%", out)
                piper.assert_not_called()
                edge.assert_not_called()

    def test_chunking_keeps_text_order_and_content(self):
        input_text = ("Đây là câu đầu tiên.\n\n" + "Xin chào, tôi đang đọc truyện. " * 200).strip()
        chunks = tdv.split_input(input_text, max_chars=128)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(x) <= 128 for x in chunks))
        self.assertEqual(" ".join(" ".join(chunks).split())," ".join(input_text.split()))

    def test_matrix_plan_and_merge_keep_two_chapter_groups(self):
        text = "Chương 1: A\nNội dung một.\n\nChương 2: B\nNội dung hai.\n\nChương 3: C\nNội dung ba."
        payload = {"voice":run_job.VIENEU_TDV_VOICE, "rate":1.0, "text":text}
        self.assertEqual(len(run_job.build_segment_matrix(text, run_job.chapters_per_group_for_voice(payload["voice"]))["include"]), 2)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            def fake_synthesize(text, rate, dest):
                dest.write_text(text, encoding="utf-8")
            with patch.object(tdv, "synthesize_vieneu", side_effect=fake_synthesize):
                for i in (1,2):
                    summary=asyncio.run(run_job.create_audio_segment(payload, root/"segments", i))
                    self.assertEqual(summary["total_segments"],2)
            def fake_merge(parts, output, work):
                output.write_bytes(b"\n".join(x.read_bytes() for x in parts))
            with patch.object(run_job, "merge_mp3", side_effect=fake_merge):
                result=run_job.merge_audio_segments(payload, root/"segments", root/"result")
            self.assertEqual(result["voice"],run_job.VIENEU_TDV_VOICE)
            self.assertEqual(result["segments"],2)
            final=(root/"result"/"au1.mp3").read_text(encoding="utf-8")
            self.assertLess(final.index("Nội dung một"),final.index("Nội dung ba"))

if __name__ == "__main__":
    unittest.main()
