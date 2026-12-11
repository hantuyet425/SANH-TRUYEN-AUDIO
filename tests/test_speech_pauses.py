import unittest
from worker.speech_pauses import plan_speech, COMMA_PAUSE, SENTENCE_PAUSE, CONTINUATION_PAUSE

class PausePolicyTests(unittest.TestCase):
    def test_comma_period_newline_are_distinct_and_newline_equals_period(self):
        parts=plan_speech('A vin dộng pháp trượng xuống đất, rồi quay lại.\nAnh nhìn kết giới\nTế đàn lật ngược!')
        self.assertEqual([p.boundary for p in parts],[',','\n','\n','!'])
        self.assertEqual([p.pause for p in parts],[COMMA_PAUSE,SENTENCE_PAUSE,SENTENCE_PAUSE,SENTENCE_PAUSE])
        self.assertLess(COMMA_PAUSE,SENTENCE_PAUSE)

    def test_single_newline_has_sentence_prosody_without_source_period(self):
        parts=plan_speech('Hai người nhìn nhau\nMột tiếng nổ vang lên.')
        self.assertEqual(parts[0].spoken_text,'Hai người nhìn nhau.')
        self.assertEqual(parts[0].pause,plan_speech('Hai người nhìn nhau. Một tiếng nổ vang lên.')[0].pause)

    def test_period_newline_blank_lines_do_not_stack_pauses(self):
        parts=plan_speech('A vin đến nơi.\r\n\r\n\nAnh dựng kết giới.')
        self.assertEqual(len(parts),2)
        self.assertEqual(parts[0].pause,SENTENCE_PAUSE)
        self.assertEqual(parts[1].text,'Anh dựng kết giới')

    def test_spaces_do_not_create_a_boundary(self):
        self.assertEqual(plan_speech('thật không      may khi anh đến.'),plan_speech('thật không may khi anh đến.'))
        self.assertEqual(len(plan_speech('thật không may khi anh đến.')),1)

    def test_forced_continuation_does_not_invent_full_stop(self):
        source='thật không may khi anh đi qua khu rừng và nhìn thấy ngọn đèn ' * 9
        parts=plan_speech(source,limit=96)
        self.assertEqual(' '.join(p.text for p in parts),' '.join(source.split()))
        self.assertTrue(all(p.pause==CONTINUATION_PAUSE and p.boundary=='' for p in parts))
        self.assertTrue(all(not p.spoken_text.endswith('.') for p in parts))

    def test_numbers_abbreviations_and_vietnamese_words_not_false_periods(self):
        parts=plan_speech('Dr. John nhận 3.14 điểm, rồi nói.\nAnh nhận 2,5 điểm.')
        self.assertEqual(len(parts),3)
        self.assertIn('3.14',parts[0].text)
        self.assertIn('2,5',parts[-1].text)
        self.assertEqual(parts[1].text,'rồi nói')

    def test_exact_user_sentence_retains_every_word(self):
        source='A vin dộng pháp trượng xuống đất. Ngay khoảnh khắc kết giới xanh biếc mở ra, tế đàn dưới chân hai người đột nhiên lật ngược!'
        parts=plan_speech(source)
        self.assertEqual([p.boundary for p in parts],['.',',','!'])
        self.assertEqual(' '.join(p.spoken_text for p in parts),source)

if __name__=='__main__':
    unittest.main()
