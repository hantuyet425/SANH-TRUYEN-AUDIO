import asyncio
import json
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave
from array import array

from worker import run_job as worker


SOURCE = "Chương 1: Đầu\nNội dung một.\n\nChương 2: Giữa\nNội dung hai.\n\nChương 3: Cuối\nNội dung ba."


class AudioFormatTests(unittest.TestCase):
    def test_all_voices_have_provider_specific_formats(self):
        for voice in worker.PIPER_VOICES:
            self.assertEqual(worker.audio_extension_for_voice(voice), "m4a")
        for voice in worker.EDGE_VOICES:
            self.assertEqual(worker.audio_extension_for_voice(voice), "mp3")

    def test_wrong_output_extension_and_mixed_group_files_are_rejected(self):
        payload = {"text": SOURCE, "voice": worker.PIPER_VOICE}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, r"au1\.m4a"):
                worker.merge_audio_segments(payload, root, root / "result", output_name="au1.mp3")
            for filename in ("tts 001-002.m4a", "tts 002-002.m4a", "tts 002-002.mp3"):
                (root / filename).write_bytes(b"audio")
            with self.assertRaisesRegex(RuntimeError, "unexpected=1"):
                worker.merge_audio_segments(payload, root, root / "result")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and ffprobe required")
    def test_piper_encodes_and_merges_real_aac_lc_without_reencoding(self):
        """Stub only model inference; use the real encoder, muxer, and decoder."""
        payload = {"text": SOURCE, "voice": worker.PIPER_VOICE, "rate": 1.25}
        real_run = subprocess.run
        commands = []
        random_generator = random.Random(123)

        def run(command, *args, **kwargs):
            if command[1:3] == ["-m", "piper"]:
                # Two seconds of reproducible, non-musical PCM as a stand-in for Piper.
                pcm = array("h", (random_generator.randint(-10000, 10000) for _ in range(44100)))
                with wave.open(command[command.index("-f") + 1], "wb") as out:
                    out.setnchannels(1)
                    out.setsampwidth(2)
                    out.setframerate(22050)
                    out.writeframes(pcm.tobytes())
                return subprocess.CompletedProcess(command, 0)
            commands.append(command)
            return real_run(command, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = root / "fake.onnx"
            model.touch()
            model.with_suffix(".onnx.json").touch()
            with patch.dict("os.environ", {"PIPER_MODEL_PATH": str(model)}), patch.object(worker.subprocess, "run", side_effect=run):
                for index in (1, 2):
                    summary = asyncio.run(worker.create_audio_segment(payload, root / "segments", index))
                    self.assertEqual(summary["file"], f"tts {index:03d}-002.m4a")
                manifest = worker.merge_audio_segments(payload, root / "segments", root / "result")

            self.assertEqual(manifest["audio_file"], "au1.m4a")
            self.assertEqual(json.loads((root / "result/manifest.json").read_text())["audio_file"], "au1.m4a")
            encodes = [command for command in commands if "-b:a" in command]
            self.assertEqual(len(encodes), 2)
            for command in encodes:
                self.assertEqual(command[command.index("-b:a") + 1], "64k")
                self.assertEqual(command[command.index("-c:a") + 1], "aac")
                self.assertEqual(command[command.index("-profile:a") + 1], "aac_low")
            merges = [command for command in commands if "-c" in command]
            self.assertEqual(len(merges), 1)
            self.assertEqual(merges[0][merges[0].index("-c") + 1], "copy")

            audiobook = root / "result/au1.m4a"
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(audiobook)
            ]))
            self.assertEqual(len(probe["streams"]), 1)
            stream = probe["streams"][0]
            self.assertEqual(stream["codec_name"], "aac")
            self.assertEqual(stream["profile"], "LC")
            self.assertEqual(stream["sample_rate"], "22050")
            self.assertEqual(stream["channels"], 1)
            self.assertAlmostEqual(float(probe["format"]["duration"]), 4.0, delta=0.15)
            raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", str(audiobook), "-f", "s16le", "-"])
            # AAC contributes priming/padding frames per independent group.
            # Allow up to a little over two 1024-sample frames per group.
            self.assertGreaterEqual(len(raw) / 44100, 4.0 - 0.05)
            self.assertAlmostEqual(len(raw) / 44100, 4.0, delta=0.25)

    def test_legacy_piper_local_and_shard_paths_use_m4a(self):
        payload = {"text": SOURCE, "voice": worker.PIPER_VOICE}

        async def fake_synthesize(text, voice, rate, destination):
            self.assertEqual(destination.suffix, ".m4a")
            destination.write_text(text, encoding="utf-8")

        def fake_merge(parts, output, work):
            self.assertTrue(all(p.suffix == ".m4a" for p in parts))
            self.assertEqual(output.suffix, ".m4a")
            output.write_text("|".join(p.read_text(encoding="utf-8") for p in parts), encoding="utf-8")

        with tempfile.TemporaryDirectory() as temporary, patch.object(worker, "synthesize_chunk", side_effect=fake_synthesize), patch.object(worker, "_concat_audio", side_effect=fake_merge):
            root = Path(temporary)
            asyncio.run(worker.create_audio(payload, root / "local"))
            for index in range(worker.MAX_CONCURRENT_SEGMENTS):
                asyncio.run(worker.create_audio_shard(payload, root / "partials", index))
            worker.merge_audio_shards(root / "partials", root / "merged")
            for folder in ("local", "merged"):
                manifest = json.loads((root / folder / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["audio_file"], "audiobook.m4a")
                self.assertTrue((root / folder / manifest["audio_file"]).is_file())
            self.assertEqual((root / "local/audiobook.m4a").read_bytes(), (root / "merged/audiobook.m4a").read_bytes())
