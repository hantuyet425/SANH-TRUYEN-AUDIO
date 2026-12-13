"""Generate and measure the real Ngoc Huyen Cloud prosody listening sample."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave
import numpy as np
from worker.piper_speech import render_wav, mp3_filter

SAMPLE = '''Chương 1: Cuộc gặp ở London.
Thật không       may khi William và Edward đến nơi, cơn mưa đã bắt đầu. Sherlock Holmes nhìn John Watson, rồi khẽ nói: chúng ta cần chờ thêm một chút.
Michael đặt chiếc vali xuống, Jack mở cửa. Bên ngoài, thành phố vẫn sáng đèn. Họ đi qua New York, rồi gặp Robert và Alice trên con tàu Black Pearl.
Không ai muốn bỏ cuộc. Cô nhìn anh, mỉm cười, rồi nói: thật không may khi mọi chuyện lại xảy ra vào hôm nay. Nhưng chúng ta vẫn còn cơ hội, hãy bình tĩnh và cùng tìm cách giải quyết.
'''


def longest_quiet_gap(audio, sr):
    size = round(sr * 0.01)
    n = len(audio) // size
    if not n:
        return 0.0
    frames = audio[:n * size].reshape(n, size)
    quiet = (np.sqrt(np.mean(frames ** 2, axis=1)) < 0.0015) & (np.max(np.abs(frames), axis=1) < 0.006)
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    return max((int(b-a) * size / sr for a,b in zip(edges[::2],edges[1::2])), default=0.0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, default=Path('models/ngochuyennew.onnx'))
    parser.add_argument('--output', type=Path, default=Path('piper-prosody-test.mp3'))
    parser.add_argument('--report', type=Path, default=Path('piper-prosody-report.json'))
    parser.add_argument('--ffmpeg', default='ffmpeg')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / 'sample.wav'
        report = render_wav(args.model, SAMPLE, wav, speed=1.25)
        sr = report['sample_rate']
        with wave.open(str(wav), 'rb') as source:
            assert source.getnchannels() == 1 and source.getsampwidth() == 2
            audio = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2').astype(np.float32) / 32768
        assert len(audio) == report['samples'] and len(audio) > sr * 10
        assert np.isfinite(audio).all() and float(np.max(np.abs(audio))) <= 1.0
        assert report['foreign_words'] >= 12
        assert report['profile'] == 'piper-soft-v2-levelled'
        assert report['noise_scale'] == report['noise_w_scale'] == 0.5
        assert report['base_speed'] == 1.0 and report['playback_speed'] == 1.25
        assert float(np.max(np.abs(audio))) <= 0.861
        assert any(item['punctuation'] == '\n' for item in report['utterances'])
        gaps = []
        for index, item in enumerate(report['utterances']):
            start = item['start_sample']
            speech = audio[start:start + item['speech_samples']]
            gap = longest_quiet_gap(speech, sr)
            gaps.append(gap)
            assert gap <= 0.46, (item['text'], gap)
            if index + 1 < len(report['utterances']):
                pause = item['pause_samples'] / sr
                if item['punctuation'] == ',':
                    assert 0.179 <= pause <= 0.181
                if item['punctuation'] in {'.', '\n'}:
                    assert 0.379 <= pause <= 0.381
        assert any('Thật không may khi William' in item['text'] for item in report['utterances'])
        report['longest_intra_phrase_quiet_seconds'] = max(gaps)
        report['duration_seconds'] = len(audio) / sr
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        args.output.with_suffix('.txt').write_text(SAMPLE, encoding='utf-8')
        subprocess.run([args.ffmpeg, '-hide_banner', '-loglevel', 'error', '-xerror', '-y', '-i', str(wav), '-af', mp3_filter(1.25), '-c:a', 'libmp3lame', '-b:a', '128k', str(args.output)], check=True)
        decoded = subprocess.check_output([args.ffmpeg, '-v', 'error', '-xerror', '-i', str(args.output), '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'])
        playback = np.frombuffer(decoded, dtype='<f4')
        assert np.isfinite(playback).all() and float(np.max(np.abs(playback))) < 0.96
        ratio = len(playback) / len(audio)
        assert 0.77 < ratio < 0.83, ratio
        print('Approved Piper profile, peak level, newline pauses, foreign names and 1.25x playback passed.')
        print(json.dumps({k:report[k] for k in ('duration_seconds','foreign_words','repaired_gaps','longest_intra_phrase_quiet_seconds')}, ensure_ascii=False))


if __name__ == '__main__':
    main()

