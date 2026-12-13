"""Exercise actual gain, timing and pitch with FFmpeg, not filter-string mocks."""
import importlib.util
import os
import shutil
import subprocess
import unittest
import json
import re
from worker.piper_speech import VOLUME_CONTROL_FILTER, LOUDNESS_FILTER, mp3_filter

FFMPEG = os.environ.get('FFMPEG') or shutil.which('ffmpeg')

@unittest.skipUnless(FFMPEG and importlib.util.find_spec('numpy'), 'Requires FFmpeg and NumPy')
class PiperVolumeTests(unittest.TestCase):
    sample_rate = 22050

    def process(self, samples, filters=None):
        import numpy as np
        data = subprocess.check_output([
            FFMPEG, '-v', 'error', '-xerror', '-f', 'f32le', '-ar', str(self.sample_rate),
            '-ac', '1', '-i', 'pipe:0', '-af', filters or VOLUME_CONTROL_FILTER, '-f', 'f32le', 'pipe:1',
        ], input=np.asarray(samples, dtype='<f4').tobytes())
        result = np.frombuffer(data, dtype='<f4')
        if filters:
            # atempo/resampling round a few milliseconds at stream edges.
            self.assertLessEqual(abs(len(result)-len(samples)), round(self.sample_rate*0.01))
        else:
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

    def test_complete_profile_lifts_quiet_speech_without_a_loud_word_jump(self):
        import numpy as np
        original = np.r_[self.tone(8, 0.03), self.tone(8, 0.06), self.tone(8, 0.03)]
        word_start = round(14 * self.sample_rate)
        word = self.tone(0.25, 0.6)
        original[word_start:word_start+len(word)] = word
        fixed = self.process(original, mp3_filter(1))
        self.assertLess(float(np.abs(fixed).max()), 0.90)
        quiet = slice(3*self.sample_rate, 6*self.sample_rate)
        self.assertGreater(float(np.mean(fixed[quiet]**2)), float(np.mean(original[quiet]**2))*4)
        ordinary = fixed[11*self.sample_rate:13*self.sample_rate]
        emphasized = fixed[word_start+round(0.05*self.sample_rate):word_start+round(0.2*self.sample_rate)]
        rise = 10*np.log10(np.mean(emphasized**2)/np.mean(ordinary**2))
        self.assertLess(float(rise), 10)
        result = subprocess.run([
            FFMPEG, '-hide_banner', '-nostats', '-f', 'f32le', '-ar', str(self.sample_rate),
            '-ac', '1', '-i', 'pipe:0', '-af', LOUDNESS_FILTER+':print_format=json', '-f', 'null', '-',
        ], input=fixed.astype('<f4').tobytes(), capture_output=True, check=True)
        blocks = re.findall(r'\{\s*"input_i".*?\}', result.stderr.decode('utf-8', 'replace'), re.S)
        measured = json.loads(blocks[-1])
        self.assertAlmostEqual(float(measured['input_i']), -18, delta=1.5)
        # LRA is a statistical target, not an instantaneous hard ceiling.
        self.assertLessEqual(float(measured['input_lra']), 6)
