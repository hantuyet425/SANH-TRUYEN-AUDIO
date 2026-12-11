"""Ngoc Huyen Cloud front end: mixed G2P, punctuation pauses, streaming PCM.

The verified Vietnamese ONNX is unchanged. English names use English phonemes
in the same utterance, not separate voices or separately rendered word clips.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import unicodedata
import wave

_VI_ASCII = re.compile(
    r"(?:ngh|ng|gh|gi|ch|kh|nh|ph|th|tr|qu|[bcdghklmnpqrstvx])?"
    r"(?:a|ai|ao|au|ay|e|eo|i|ia|iu|o|oa|oai|oay|oe|oi|u|ua|uai|uay|ui|uy|uya|uyu|y)"
    r"(?:ch|ng|nh|[cmnpt])?\Z", re.I)
_WORD = re.compile(r"(?<!\w)[A-Za-z]+(?:['’][A-Za-z]+)*(?!\w)")
_ACRONYMS = frozenset('HP MP XP EXP CPU GPU USB AI NPC RPG VIP PDF TXT TV DNA ADN'.split())
# Names which overlap valid unaccented Vietnamese syllables. Match their
# capitalized spelling only, so normal words such as 'tom' are not changed.
_AMBIGUOUS_NAMES = frozenset('Tom Tim Ben Sam Dan Ken Kim Bob Bill Max'.split())
_ABBREVIATIONS = frozenset('mr mrs ms dr prof sr jr st vs etc'.split())
_PAUSES = {',': 0.16, ';': 0.22, ':': 0.22, '.': 0.34, '!': 0.34, '?': 0.34}


@dataclass(frozen=True)
class Utterance:
    text: str
    punctuation: str
    pause: float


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
    # A wrapped line or repeated space is not a sentence boundary.
    return ' '.join(text.split())


def _boundary(text: str, index: int) -> bool:
    mark = text[index]
    if mark in '.,' and index and index + 1 < len(text) and text[index-1].isdigit() and text[index+1].isdigit():
        return False
    if mark == '.':
        word = re.search(r'(?<!\w)([A-Za-z]+)$', text[:index])
        if word and (word.group(1).lower() in _ABBREVIATIONS or len(word.group(1)) == 1):
            return False
    return True


def speech_plan(text: str, limit: int = 360) -> list[Utterance]:
    if limit < 32:
        raise ValueError('Utterance limit must be at least 32 characters.')
    text = normalize_text(text)
    result = []

    def append(phrase: str, punctuation: str):
        phrase = phrase.strip()
        while len(phrase) > limit:
            cut = phrase.rfind(' ', limit // 2, limit + 1)
            if cut < 0:
                cut = limit
            part, phrase = phrase[:cut].strip(), phrase[cut:].strip()
            if any(c.isalnum() for c in part):
                # Exceptional unpunctuated prose: no sentence-like break.
                result.append(Utterance(part, '', 0.025))
        if any(c.isalnum() for c in phrase):
            result.append(Utterance(phrase, punctuation, _PAUSES.get(punctuation, 0.025)))
        elif punctuation and result:
            previous = result[-1]
            if _PAUSES[punctuation] > previous.pause:
                result[-1] = Utterance(previous.text, punctuation, _PAUSES[punctuation])

    start = 0
    for i, char in enumerate(text):
        if char in _PAUSES and _boundary(text, i):
            append(text[start:i], char)
            start = i + 1
    append(text[start:], '')
    if not result:
        raise RuntimeError('Piper input contains no readable text.')
    return result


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
    active = np.flatnonzero(~quiet)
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
    fade = min(round(0.004 * sample_rate), len(cleaned) // 2)
    if fade:
        cleaned[:fade] *= np.linspace(0, 1, fade)
        cleaned[-fade:] *= np.linspace(1, 0, fade)
    return cleaned, repaired


def render_wav(model: Path, text: str, output: Path, speed: float = 1.0) -> dict:
    import numpy as np
    from piper import PiperVoice
    from piper.config import SynthesisConfig
    from piper.phonemize_espeak import EspeakPhonemizer
    if not 0.5 <= speed <= 2.0:
        raise ValueError('Speed must be between 0.5 and 2.0.')
    plan = speech_plan(text)
    voice = PiperVoice.load(str(model))
    g2p = MixedPhonemizer(EspeakPhonemizer(voice.espeak_data_dir), voice.config.phoneme_id_map)
    config = SynthesisConfig(length_scale=1.0 / speed)
    output.parent.mkdir(parents=True, exist_ok=True)
    utterances, repaired, total = [], 0, 0
    with wave.open(str(output), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(voice.config.sample_rate)
        for index, part in enumerate(plan):
            phonemes = g2p.phrase(part.text, part.punctuation)
            raw = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(phonemes), config)
            audio, fixed = tidy_pcm(raw, voice.config.sample_rate)
            repaired += fixed
            # Scale pauses moderately with reading speed, independently of pitch.
            pause = part.pause / speed if index + 1 < len(plan) else 0.0
            silence = np.zeros(round(pause * voice.config.sample_rate), dtype=np.int16)
            stream.writeframes((audio * 32767).astype('<i2').tobytes())
            stream.writeframes(silence.astype('<i2').tobytes())
            utterances.append({'text': part.text, 'punctuation': part.punctuation,
                               'start_sample': total, 'speech_samples': len(audio),
                               'pause_samples': len(silence), 'repaired_gaps': fixed})
            total += len(audio) + len(silence)
            if (index + 1) % 25 == 0:
                print(f'Piper: {index + 1}/{len(plan)} phrases', flush=True)
    return {'sample_rate': voice.config.sample_rate, 'samples': total,
            'foreign_words': g2p.foreign_count, 'repaired_gaps': repaired,
            'utterances': utterances}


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
