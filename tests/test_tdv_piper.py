import asyncio
import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from worker import run_job
from tools import prepare_tdv_model as tdv

class TDVPiperTests(unittest.TestCase):
    def test_grouping_and_alias(self):
        for voice, size, flags in (
            ("vi-VN-NamMinhNeural",1,{"piper":False,"tdv_piper":False}),
            ("vi-VN-HoaiMyNeural",1,{"piper":False,"tdv_piper":False}),
            ("piper-ngochuyen",2,{"piper":True,"tdv_piper":False}),
            ("piper-truyendocviet",2,{"piper":True,"tdv_piper":True}),
            ("vieneu-truyendocviet",2,{"piper":True,"tdv_piper":True}),
        ):
            self.assertEqual(size,run_job.chapters_per_group_for_voice(voice))
            self.assertEqual(flags,run_job.voice_runtime_flags(voice))
        self.assertEqual(run_job.normalize_voice("vieneu-truyendocviet"),run_job.PIPER_TDV_VOICE)
        self.assertNotIn("vieneu-truyendocviet",run_job.SUPPORTED_VOICES)
        with self.assertRaises(RuntimeError):run_job.normalize_voice("vieneu-ngochuyen")
    def test_piper_routing_preserves_nh(self):
        out=Path("sample.mp3")
        with patch.object(run_job,"synthesize_piper") as piper,patch.object(run_job.edge_tts,"Communicate") as edge:
            asyncio.run(run_job.synthesize_chunk("Xin chào",run_job.PIPER_VOICE,"+0%",out))
            piper.assert_called_once_with("Xin chào","+0%",out)
            piper.reset_mock()
            for voice in (run_job.PIPER_TDV_VOICE,run_job.TDV_LEGACY_ID):
                asyncio.run(run_job.synthesize_chunk("Xin chào",voice,"+0%",out))
                piper.assert_called_once_with("Xin chào","+0%",out,model_path=Path("models/truyendocviet.onnx"))
                piper.reset_mock()
            edge.assert_not_called()
    def test_verified_assembly_and_fail_closed(self):
        data=b"abcdefg";cfg=b'{"audio":1}'
        hashes={"truyendocviet.onnx":hashlib.sha256(data).hexdigest(),
                "truyendocviet.onnx.json":hashlib.sha256(cfg).hexdigest()}
        with tempfile.TemporaryDirectory() as tmp,patch.object(tdv,"MODEL_FILES",hashes),patch.object(tdv,"MODEL_BYTES",7),patch.object(tdv,"PART_SIZE",3),patch.object(tdv,"PART_COUNT",3):
            root=Path(tmp);archive=root/"archive.zip";out=root/"models"
            def make(part2):
                with zipfile.ZipFile(archive,"w") as z:
                    for name,b in [("000",b"abc"),("001",part2),("002",b"g")]:z.writestr("a/model/parts/"+name+".bin",b)
                    z.writestr("a/model/truyendocviet.onnx.json",cfg)
            make(b"def");tdv.unpack_pinned_bundle(archive,out)
            self.assertEqual(data,(out/"truyendocviet.onnx").read_bytes())
            tdv.ensure_model(out,verify_only=True)
            make(b"xyz")
            with self.assertRaises(RuntimeError):tdv.unpack_pinned_bundle(archive,out)
            self.assertEqual(data,(out/"truyendocviet.onnx").read_bytes())
            (out/"truyendocviet.onnx").write_bytes(b"invalid")
            with self.assertRaises(RuntimeError):tdv.ensure_model(out,verify_only=True)
if __name__=="__main__":unittest.main()
