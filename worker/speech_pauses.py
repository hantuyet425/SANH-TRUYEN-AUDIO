"""Approved speech boundaries: comma short, period and newline equal."""
from dataclasses import dataclass, replace
import re
import unicodedata

COMMA_PAUSE = 0.18
SENTENCE_PAUSE = 0.38
CONTINUATION_PAUSE = 0.04
PAUSES = {',': COMMA_PAUSE, '.': SENTENCE_PAUSE, '!': SENTENCE_PAUSE,
          '?': SENTENCE_PAUSE, '\n': SENTENCE_PAUSE, ';': 0.24, ':': 0.24}
ABBREVIATIONS = frozenset('mr mrs ms dr prof sr jr st vs etc'.split())

@dataclass(frozen=True)
class SpeechPart:
    text: str
    boundary: str
    pause: float

    @property
    def punctuation(self):
        return self.boundary

    @property
    def spoken_text(self):
        # A real newline has the same closing prosody as a full stop.
        return self.text + ('.' if self.boundary == '\n' else self.boundary)


def _is_boundary(text, index):
    char = text[index]
    if char in '.,' and 0 < index < len(text) - 1 and text[index-1].isdigit() and text[index+1].isdigit():
        return False
    if char == '.':
        match = re.search(r'(?<!\w)([A-Za-z]+)$', text[:index])
        if match and (len(match[1]) == 1 or match[1].lower() in ABBREVIATIONS):
            return False
    return True


def plan_speech(text, limit=256):
    if limit < 32:
        raise ValueError('limit must be at least 32')
    text = unicodedata.normalize('NFC', text).replace('\r\n', '\n').replace('\r', '\n')
    text = text.translate(str.maketrans({'。': '.', '，': ',', '！': '!', '？': '?', '；': ';', '：': ':'}))
    parts = []

    def append(body, boundary):
        body = ' '.join(body.split())
        if not any(ch.isalnum() for ch in body):
            if parts and boundary and PAUSES[boundary] >= parts[-1].pause:
                # A period followed by a newline is ONE sentence pause.
                parts[-1] = replace(parts[-1], boundary=boundary, pause=PAUSES[boundary])
            return
        while len(body) > limit:
            cut = body.rfind(' ', limit // 2, limit + 1)
            if cut < 0:
                cut = body.find(' ', limit)
                if cut < 0:
                    break  # Keep a single overlong word intact.
            # Keep the known two-syllable proper name on one side of a split.
            if re.search(r'(?i)(?<!\w)a$', body[:cut]) and re.match(r'(?i)\s+vin(?!\w)', body[cut:]):
                earlier = body.rfind(' ', 0, cut)
                cut = earlier if earlier > 0 else min(len(body), cut + 4)
            parts.append(SpeechPart(body[:cut].strip(), '', CONTINUATION_PAUSE))
            body = body[cut:].strip()
        if body:
            parts.append(SpeechPart(body, boundary, PAUSES.get(boundary, CONTINUATION_PAUSE)))

    start = 0
    for index, char in enumerate(text):
        if char in PAUSES and _is_boundary(text, index):
            append(text[start:index], char)
            start = index + 1
    append(text[start:], '')
    if not parts:
        raise ValueError('No readable text')
    return parts
