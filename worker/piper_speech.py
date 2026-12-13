"""Ngoc Huyen Cloud front end: mixed G2P, punctuation pauses, streaming PCM.

The verified Vietnamese ONNX is unchanged. English names use English phonemes
in the same utterance, not separate voices or separately rendered word clips.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path
import re
import unicodedata
import wave
import os
import tempfile

try:
    from worker.speech_pauses import SpeechPart as Utterance, plan_speech
except ModuleNotFoundError:
    from speech_pauses import SpeechPart as Utterance, plan_speech

_VI_ASCII = re.compile(
    r"(?:ngh|ng|gh|gi|ch|kh|nh|ph|th|tr|qu|[bcdghklmnpqrstvx])?"
    r"(?:a|ai|ao|au|ay|e|eo|i|ia|iu|o|oa|oai|oay|oe|oi|u|ua|uai|uay|ui|uy|uya|uyu|y)"
    r"(?:ch|ng|nh|[cmnpt])?\Z", re.I)
_WORD = re.compile(r"(?<!\w)[A-Za-z]+(?:['’][A-Za-z]+)*(?!\w)")
_ACRONYMS = frozenset('HP MP XP EXP CPU GPU USB AI NPC RPG VIP PDF TXT TV DNA ADN'.split())
# Names which overlap valid unaccented Vietnamese syllables. Match their
# capitalized spelling only, so normal words such as 'tom' are not changed.
_AMBIGUOUS_NAMES = frozenset('Tom Tim Ben Sam Dan Ken Kim Bob Bill Max'.split())
SOFT_PROFILE = "piper-soft-v3-even"
SOFT_NOISE_SCALE = 0.5
SOFT_NOISE_W_SCALE = 0.5
# Downward gain only: control isolated loud words without boosting quiet speech.
VOLUME_CONTROL_FILTER = 'acompressor=threshold=0.16:ratio=4:attack=5:release=180:makeup=1:knee=2:detection=rms'
# Lift controlled speech to a consistent listening level, with a true-peak ceiling.
LOUDNESS_FILTER = 'loudnorm=I=-18:LRA=4:TP=-2'


def mp3_filter(speed: float) -> str:
    """Keep the approved timbre, tame loud syllables, and restore clear, even loudness."""
    if not 0.5 <= speed <= 2.0:
        raise ValueError('Speed must be between 0.5 and 2.0.')
    return (f'atempo={speed:g},highpass=f=65,'
            'equalizer=f=3600:t=q:w=1:g=-1.8,'
            'equalizer=f=6500:t=q:w=1:g=-1.2,'
            f'{VOLUME_CONTROL_FILTER},{LOUDNESS_FILTER},'
            'aresample=22050,alimiter=limit=0.88:level=0:latency=1')


def normalize_text(text: str) -> str:
    text = unicodedata.normalize('NFC', text)
    text = text.translate(str.maketrans({'。': '.', '！': '!', '？': '?', '，': ',',
                                       '、': ',', '；': ';', '：': ':'}))
    text = re.sub(r'(?<=\d)[ \t]*[-‐‑–—][ \t]*(?=\d)', ' đến ', text)
    text = re.sub(r'(?<!\w)[-−](?=\d)', ' âm ', text)
    text = re.sub(r'(?<=\w)[ \t]*[-‐‑]+[ \t]*(?=\w)', ' ', text)
    text = re.sub(r'(?m)^[ \t]*[-‐‑–—]+[ \t]*', '', text)
    text = re.sub(r'[-‐‑–—]+', ', ', text)
    text = re.sub(r'[【】\[\]{}()〈〉《》「」『』“”„«»"]', ' ', text)
    text = re.sub(r"(?<!\w)['‘’]+|['‘’]+(?!\w)", ' ', text)
    text = re.sub(r'(?<=\d)[ \t]*%', ' phần trăm', text)
    text = re.sub(r'(?<=\d)[ \t]*/[ \t]*(?=\d)', ' trên ', text)
    text = re.sub(r'×[ \t]*(?=\d)', ' nhân ', text)
    text = re.sub(r'[→⇒]', ' thành ', text)
    text = re.sub(r'(?:\.{2,}|…+)', '.', text)
    text = re.sub(r'[~～*#_•◆★☆|`\\]', ' ', text)
    # Horizontal spaces are silent; explicit line breaks are sentence pauses.
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return '\n'.join(' '.join(line.split()) for line in text.split('\n')).strip()


def speech_plan(text: str, limit: int = 256) -> list[Utterance]:
    return plan_speech(normalize_text(text), limit=limit)


def is_foreign(word: str) -> bool:
    if word in _ACRONYMS:
        return False
    return word in _AMBIGUOUS_NAMES or _VI_ASCII.fullmatch(word) is None


class MixedPhonemizer:
    def __init__(self, native, symbols):
        self.native = native
        self.symbols = frozenset(symbols)
        self.foreign_count = 0

    def _phonemes(self, language: str, text: str) -> str:
        sentences = self.native.phonemize(language, text)
        value = ' '.join(''.join(sentence) for sentence in sentences)
        # All symbols must belong to the existing model; no invented IDs.
        value = unicodedata.normalize('NFD', value)
        value = value.replace('͡', '').replace('͜', '').replace('\u200d', '')
        return ''.join(ch for ch in value if ch in self.symbols and ch not in '_^$!?.,;:()\"').strip()

    @lru_cache(maxsize=8192)
    def english(self, word: str) -> str:
        return self._phonemes('en-us', word)

    def phrase(self, text: str, punctuation: str = '') -> list[str]:
        parts = []
        start = 0
        for match in _WORD.finditer(text):
            if not is_foreign(match.group()):
                continue
            english = self.english(match.group().replace('’', "'").lower())
            if not english:
                raise RuntimeError(f'Cannot phonemize foreign name: {match.group()}')
            if match.start() > start:
                parts.append(self._phonemes('vi', text[start:match.start()]))
            parts.append(english)
            self.foreign_count += 1
            start = match.end()
        if start < len(text):
            parts.append(self._phonemes('vi', text[start:]))
        value = ' '.join(p for p in parts if p)
        if not value:
            raise RuntimeError(f'Cannot phonemize utterance: {text[:80]}')
        # Keep phrase-final prosody in the model as well as the PCM pause.
        return list(value + (punctuation if punctuation in self.symbols else ''))


def tidy_pcm(samples, sample_rate: int):
    """Trim generated boundary silence; cap only sustained very quiet gaps.

    Speech is untouched. This is applied before adding punctuation pauses,
    so a legitimate period or comma is never removed by the gap repair.
    """
    import numpy as np
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not audio.size or not np.isfinite(audio).all():
        raise RuntimeError('Piper produced invalid PCM.')
    size = max(1, round(sample_rate * 0.01))
    count = (len(audio) + size - 1) // size
    padded = np.pad(audio, (0, count * size - len(audio))).reshape(count, size)
    rms = np.sqrt(np.mean(padded * padded, axis=1))
    peak = np.max(np.abs(padded), axis=1)
    quiet = (rms < 0.0015) & (peak < 0.006)
    edge_active = np.mean(np.abs(padded), axis=1) > 10 ** (-52 / 20)
    active = np.flatnonzero(edge_active)
    if not active.size:
        raise RuntimeError('Piper produced silent PCM.')
    first = max(0, int(active[0]) * size - round(0.015 * sample_rate))
    last = min(len(audio), (int(active[-1]) + 1) * size + round(0.015 * sample_rate))
    changes = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    parts, cursor, repaired = [], first, 0
    for start_frame, end_frame in zip(changes[::2], changes[1::2]):
        start, end = int(start_frame) * size, min(int(end_frame) * size, len(audio))
        if start <= first or end >= last or end - start <= round(0.45 * sample_rate):
            continue
        keep = round(0.045 * sample_rate)
        # Preserve the edges of the pause and remove only its quiet middle.
        parts.append(audio[cursor:start + keep])
        cursor = end - keep
        repaired += 1
    parts.append(audio[cursor:last])
    cleaned = np.concatenate(parts).copy()
    peak_value = float(np.max(np.abs(cleaned)))
    if peak_value > 0.98:
        cleaned *= 0.98 / peak_value
    # Small boundary fade avoids clicks at a cut or a zero-filled pause.
    fade = min(int(0.003 * sample_rate), len(cleaned) // 2)
    if fade:
        ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fade))).astype(np.float32)
        cleaned[:fade] *= ramp
        cleaned[-fade:] *= ramp[::-1]
    return cleaned, repaired


def level_wav(path: Path, gain: float) -> None:
    """Apply the accepted clip's global level with bounded memory for long books."""
    import numpy as np
    handle = tempfile.NamedTemporaryFile(prefix='.piper-level-', suffix='.wav', dir=path.parent, delete=False)
    pending = Path(handle.name)
    handle.close()
    try:
        with wave.open(str(path), 'rb') as source, wave.open(str(pending), 'wb') as target:
            target.setparams(source.getparams())
            while True:
                block = source.readframes(32768)
                if not block:
                    break
                values = np.frombuffer(block, dtype='<i2').astype(np.float32) * gain
                target.writeframes(np.clip(values, -32767, 32767).astype('<i2').tobytes())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def render_wav(model: Path, text: str, output: Path, speed: float = 1.0) -> dict:
    """Render at the model's natural pace; playback speed/EQ are applied at encode.

    This is the approved #1 Piper recipe: native Vietnamese phonemes, 0.5/0.5
    generator noise, no sentence-by-sentence loudness boost, and global level.
    Existing mixed English pronunciation is used only for foreign-name phrases.
    """
    import numpy as np
    from piper import PiperVoice
    from piper.config import SynthesisConfig
    from piper.phonemize_espeak import EspeakPhonemizer
    mp3_filter(speed)  # validate before loading a model
    plan = speech_plan(text)
    voice = PiperVoice.load(str(model))
    g2p = MixedPhonemizer(EspeakPhonemizer(voice.espeak_data_dir), voice.config.phoneme_id_map)
    config = SynthesisConfig(length_scale=1.0, noise_scale=SOFT_NOISE_SCALE,
                             noise_w_scale=SOFT_NOISE_W_SCALE, normalize_audio=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    utterances, repaired, total = [], 0, 0
    active_squares, active_count, peak = 0.0, 0, 0.0
    with wave.open(str(output), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(voice.config.sample_rate)
        for index, part in enumerate(plan):
            if any(is_foreign(m.group()) for m in _WORD.finditer(part.text)):
                punctuation = '.' if part.punctuation == '\n' else part.punctuation
                phonemes = g2p.phrase(part.text, punctuation)
                raw = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(phonemes), config)
            else:
                chunks = [c.audio_float_array for c in voice.synthesize(part.spoken_text, syn_config=config)]
                if not chunks:
                    raise RuntimeError('Piper returned no sentence audio.')
                raw = np.concatenate(chunks)
            audio, fixed = tidy_pcm(raw, voice.config.sample_rate)
            repaired += fixed
            active = audio[np.abs(audio) > 0.002]
            active_squares += float(np.sum(active.astype(np.float64) ** 2))
            active_count += len(active)
            peak = max(peak, float(np.max(np.abs(audio))))
            # Keep pauses at base speed, then retime the complete waveform once.
            pause = part.pause if index + 1 < len(plan) else 0.0
            silence = np.zeros(round(pause * voice.config.sample_rate), dtype='<i2')
            stream.writeframes((audio * 32767).astype('<i2').tobytes())
            stream.writeframes(silence.tobytes())
            utterances.append({'text': part.text, 'punctuation': part.punctuation,
                               'start_sample': total, 'speech_samples': len(audio),
                               'pause_samples': len(silence), 'repaired_gaps': fixed})
            total += len(audio) + len(silence)
            if (index + 1) % 25 == 0:
                print(f'Piper: {index + 1}/{len(plan)} phrases', flush=True)
    if not active_count or peak <= 0:
        raise RuntimeError('Piper returned no audible speech.')
    rms = (active_squares / active_count) ** 0.5
    gain = min(0.09 / max(rms, 1e-6), 0.86 / peak)
    level_wav(output, gain)
    return {'sample_rate': voice.config.sample_rate, 'samples': total,
            'foreign_words': g2p.foreign_count, 'repaired_gaps': repaired,
            'utterances': utterances, 'profile': SOFT_PROFILE, 'level_gain': gain,
            'noise_scale': SOFT_NOISE_SCALE, 'noise_w_scale': SOFT_NOISE_W_SCALE,
            'base_speed': 1.0, 'playback_speed': speed, 'encode_filter': mp3_filter(speed)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--speed', type=float, default=1.0)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    report = render_wav(args.model, args.input.read_text(encoding='utf-8'), args.output, args.speed)
    if args.report:
        import json
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"Piper: {len(report['utterances'])} phrases, {report['foreign_words']} foreign words, {report['repaired_gaps']} gaps repaired.", flush=True)


if __name__ == '__main__':
    main()

