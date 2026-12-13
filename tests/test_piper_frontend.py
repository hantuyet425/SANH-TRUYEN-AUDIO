import importlib.util
import unittest
from worker.piper_speech import MixedPhonemizer, is_foreign, normalize_text, speech_plan, tidy_pcm, level_wav, mp3_filter

class PiperFrontendTests(unittest.TestCase):
    def test_spaces_are_silent_but_newline_matches_a_period(self):
        self.assertEqual(speech_plan('Thật không       may khi anh đến.'), speech_plan('Thật không may khi anh đến.'))
        line = speech_plan('Thật không may\nkhi anh đến.')
        sentence = speech_plan('Thật không may. khi anh đến.')
        self.assertEqual(len(line), 2)
        self.assertEqual(line[0].pause, sentence[0].pause)
        self.assertEqual(line[0].punctuation, '\n')

    def test_period_pause_exceeds_comma_pause(self):
        plan = speech_plan('Anh nhìn cô, rồi nói. Hãy đi!')
        self.assertEqual([p.text for p in plan], ['Anh nhìn cô', 'rồi nói', 'Hãy đi'])
        self.assertEqual([p.punctuation for p in plan], [',', '.', '!'])
        self.assertGreater(plan[1].pause, plan[0].pause)

    def test_decimal_and_name_initial_are_not_false_boundaries(self):
        plan = speech_plan('Dr. John nhận 3.14 điểm, J. K. Rowling nhận 2,5 điểm.')
        self.assertEqual(len(plan), 2)
        self.assertIn('Dr. John', plan[0].text)
        self.assertIn('3.14', plan[0].text)
        self.assertIn('J. K. Rowling', plan[1].text)
        self.assertIn('2,5', plan[1].text)

    def test_unpunctuated_long_prose_keeps_words_and_uses_continuation_pause(self):
        text = 'thật không may khi anh đến nơi trời vẫn đang mưa ' * 30
        plan = speech_plan(text, limit=120)
        self.assertEqual(' '.join(p.text for p in plan), normalize_text(text))
        self.assertTrue(all(p.pause <= 0.04 and not p.punctuation for p in plan))

    def test_punctuation_runs_make_one_pause_and_preserve_words(self):
        plan = speech_plan('Xin chào...!!!, Anh đến rồi。')
        self.assertEqual([p.text for p in plan], ['Xin chào', 'Anh đến rồi'])
        self.assertEqual(len(plan), 2)

    def test_vietnamese_not_mistaken_for_foreign_names(self):
        for word in ('that', 'khong', 'may', 'khi', 'anh', 'den', 'ko', 'AI', 'CPU'):
            self.assertFalse(is_foreign(word), word)
        for word in ('William', 'Edward', 'Sherlock', 'Holmes', 'John', 'Watson', 'Michael', 'Jack', 'London', 'Tom'):
            self.assertTrue(is_foreign(word), word)

    def test_mixed_g2p_keeps_names_inside_one_utterance(self):
        class Native:
            calls = []
            def phonemize(self, language, text):
                self.calls.append((language, text))
                return [list('a' if language == 'vi' else 'b')]
        native = Native()
        g2p = MixedPhonemizer(native, set('ab ,.^$_'))
        phonemes = g2p.phrase('William gặp John, thật không may khi anh đến', '.')
        self.assertEqual(phonemes[-1], '.')
        self.assertEqual(g2p.foreign_count, 2)
        self.assertIn(('en-us', 'william'), native.calls)
        self.assertIn(('en-us', 'john'), native.calls)
        self.assertTrue(any(lang == 'vi' and 'thật không may khi' in text for lang,text in native.calls))
        self.assertNotIn('_', phonemes)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'PCM tests run after Piper installation')
    def test_pcm_removes_long_internal_silence_without_deleting_speech(self):
        import numpy as np
        sr = 22050
        tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(sr // 5) / sr)).astype(np.float32)
        raw = np.r_[np.zeros(sr), tone, np.zeros(sr), tone, np.zeros(sr)]
        clean, repaired = tidy_pcm(raw, sr)
        self.assertEqual(repaired, 1)
        self.assertLess(len(clean) / sr, 0.56)
        self.assertEqual(np.count_nonzero(np.abs(clean) > 0.05), np.count_nonzero(np.abs(raw) > 0.05))

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'PCM tests run after Piper installation')
    def test_pcm_preserves_short_pause(self):
        import numpy as np
        sr = 22050
        tone = np.full(sr // 5, 0.1, dtype=np.float32)
        raw = np.r_[tone, np.zeros(sr // 5), tone]
        clean, repaired = tidy_pcm(raw, sr)
        self.assertEqual(repaired, 0)
        self.assertEqual(len(clean), len(raw))

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'PCM tests run after Piper installation')
    def test_invalid_pcm_is_rejected(self):
        import numpy as np
        for raw in (np.zeros(100), np.array([np.nan]), np.array([])):
            with self.assertRaises(RuntimeError):
                tidy_pcm(raw, 22050)

    def test_approved_soft_filter_keeps_speed_separate_from_pitch(self):
        self.assertEqual(mp3_filter(1.25), 'atempo=1.25,highpass=f=65,equalizer=f=3600:t=q:w=1:g=-1.8,equalizer=f=6500:t=q:w=1:g=-1.2,acompressor=threshold=0.16:ratio=4:attack=5:release=180:makeup=1:knee=2:detection=rms,loudnorm=I=-18:LRA=4:TP=-2,aresample=22050,alimiter=limit=0.88:level=0:latency=1')
        for value in (0.4, 2.1):
            with self.assertRaises(ValueError):
                mp3_filter(value)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'PCM tests run after Piper installation')
    def test_global_level_preserves_pcm_length_and_exact_pauses(self):
        import numpy as np
        import tempfile, wave
        from pathlib import Path
        raw = np.r_[np.full(22050, 10000, dtype=np.int16), np.zeros(8379, dtype=np.int16), np.full(22050, -10000, dtype=np.int16)].astype('<i2')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'level.wav'
            with wave.open(str(path), 'wb') as target:
                target.setparams((1, 2, 22050, 0, 'NONE', 'not compressed'))
                target.writeframes(raw.tobytes())
            level_wav(path, 0.5)
            with wave.open(str(path), 'rb') as source:
                result = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2')
                self.assertEqual(source.getframerate(), 22050)
            self.assertEqual(len(result), len(raw))
            self.assertTrue(np.array_equal(result[22050:30429], raw[22050:30429]))
            self.assertEqual(int(result[0]), 5000)
            self.assertEqual(int(result[-1]), -5000)

