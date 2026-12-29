"""Tell whether a text is English, by its most common small words."""

import re

_NOISE = re.compile(r"```.*?```|https?://\S+", re.DOTALL)
_WORD = re.compile(r"[^\W\d_]+")
_MAX_CHARACTERS = 20_000
_MIN_LETTERS = 200  # Less can't be judged

# Words that are common in English, or in other languages, but not in both. The rows
# are German, French, Spanish, Portuguese, Italian, Dutch, the Nordic languages, and
# Polish with Turkish.
_ENGLISH_WORDS = """
the and of to is that for with are this it you your be have from by not our their
which has can will how what new more
"""
_OTHER_WORDS = """
der das und ist nicht mit ein eine auf für von den dem sich auch wird
le les des et est une du pour dans que qui sur pas avec
el los las una por para del con más como
os um uma não mais dos na
il di che per sono della nel è
het een van dat niet op zijn voor
og det som er på til och att är av
w nie się z jest że ve bir bu için
"""
_ENGLISH = frozenset(_ENGLISH_WORDS.split())
_OTHER = frozenset(_OTHER_WORDS.split())


def is_english(text: str) -> bool:
    """False only for text that is clearly in another language."""
    text = _NOISE.sub(" ", text[:_MAX_CHARACTERS]).lower()
    letters = [c for c in text if c.isalpha()]
    if len(letters) < _MIN_LETTERS:
        return True
    if sum(c > "\u024f" for c in letters) > len(letters) / 2:  # Not Latin script
        return False
    words = _WORD.findall(text)
    english = sum(word in _ENGLISH for word in words)
    other = sum(word in _OTHER for word in words)
    # Names in an English text can add a few foreign words
    return other <= english or other < len(words) * 0.05
