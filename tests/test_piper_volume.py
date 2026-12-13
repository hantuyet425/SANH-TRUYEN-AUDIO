"""Exercise actual gain, timing and pitch with FFmpeg, not filter-string mocks."""
import importlib.util
import os
import shutil
import subprocess
import unittest
from worker.piper_speech import VOLUME_CONTROL_FILTER

FFMPEG = os.environ.get('FFMPEG') or shutil.which('ffmpeg')

@unittest.skipUnless(FFMPEG and importlib.util.find_spec('numpy'), 'Requires FFmpeg and NumPy')
class PiperVolumeTests(unittest.TestCase):
    sample_rate = 22050

    def process(self, samples):
        import numpy as np
        data = subprocess.check_output([
            FFMPEG, '-v', 'error', '-xerror', '-f', 'f32le', '-ar', str(self.sample_rate),
            '-ac', '1', '-i', 'pipe:0', '-af', VOLUME_CONTROL_FILTER, '-f', 'f32le', 'pipe:1',
        ], input=np.asarray(samples, dtype='<f4').tobytes())
        result = np.frombuffer(data, dtype='<f4')
        self.assertEqual(len(result), len(samples))
        self.assertTrue(np.isfinite(result).all())
        return result

    def tone(self, seconds, amplitude):
        import numpy as np
        t = np.arange(round(seconds * self.sample_rate)) / self.sample_rate
        return amplitude * np.sin(2 * np.pi * 220 * t)

    def test_quiet_speech_is_not_boosted(self):
        import numpy as np
        original = self.tone(2, 0.05)
        fixed = self.process(original)
        np.testing.assert_allclose(fixed, original, atol=1e-6)

    def test_loud_word_is_reduced_and_level_recovers(self):
        import numpy as np
        original = np.r_[self.tone(1.5, 0.10), self.tone(0.5, 0.65), self.tone(2, 0.10)]
        fixed = self.process(original)
        section = slice(round(1.65 * self.sample_rate), round(1.95 * self.sample_rate))
        ratio = np.sqrt(np.mean(original[section]**2) / np.mean(fixed[section]**2))
        self.assertGreater(20 * np.log10(ratio), 5)
        recovered = slice(round(3.5 * self.sample_rate), round(3.9 * self.sample_rate))
        np.testing.assert_allclose(fixed[recovered], original[recovered], atol=0.001)
        self.assertLessEqual(np.max(np.abs(fixed)), np.max(np.abs(original)) + 1e-6)
        # The dominant frequency stays 220 Hz through gain reduction.
        segment = fixed[section]
        spectrum = np.abs(np.fft.rfft(segment * np.hanning(len(segment))))
        frequency = np.fft.rfftfreq(len(segment), 1 / self.sample_rate)[spectrum.argmax()]
        self.assertAlmostEqual(frequency, 220, delta=4)

    def test_silence_and_punctuation_pause_samples_are_preserved(self):
        import numpy as np
        leading = self.tone(1, 0.5)
        pause = np.zeros(round(0.38 * self.sample_rate))
        original = np.r_[leading, pause, self.tone(1, 0.05)]
        fixed = self.process(original)
        np.testing.assert_array_equal(fixed[len(leading):len(leading)+len(pause)], pause)
