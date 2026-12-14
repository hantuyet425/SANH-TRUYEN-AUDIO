import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_piper_model as model


class ModelDownloadTests(unittest.TestCase):
    def test_verified_cache_never_calls_network(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'voice.onnx').write_bytes(b'good')
            with patch.object(model, 'MODEL_FILES', {'voice.onnx': hashlib.sha256(b'good').hexdigest()}), patch.object(model.subprocess, 'run') as run:
                model.ensure_model(root)
                model.ensure_model(root, verify_only=True)
                run.assert_not_called()

    def test_failed_download_keeps_existing_file_and_cleans_partial(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'voice.onnx').write_bytes(b'old')
            def fail(command, **kwargs):
                Path(command[command.index('--output')+1]).write_bytes(b'partial')
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])
            with patch.object(model, 'MODEL_FILES', {'voice.onnx': hashlib.sha256(b'good').hexdigest()}), patch.object(model.subprocess, 'run', side_effect=fail):
                with self.assertRaises(subprocess.TimeoutExpired):
                    model.ensure_model(root)
            self.assertEqual((root/'voice.onnx').read_bytes(), b'old')
            self.assertEqual([p.name for p in root.iterdir()], ['voice.onnx'])

    def test_wrong_download_is_never_installed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def download(command, **kwargs):
                Path(command[command.index('--output')+1]).write_bytes(b'wrong')
            with patch.object(model, 'MODEL_FILES', {'voice.onnx': hashlib.sha256(b'good').hexdigest()}), patch.object(model.subprocess, 'run', side_effect=download):
                with self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
                    model.ensure_model(root)
            self.assertFalse((root/'voice.onnx').exists())

    def test_segment_verification_never_downloads_missing_model(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(model.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Missing or invalid'):
                model.ensure_model(Path(temp), verify_only=True)
            run.assert_not_called()
