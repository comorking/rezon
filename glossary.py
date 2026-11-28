"""Read the owner-supplied glossary without making normative decisions."""
from pathlib import Path
import re


def definition(question):
    text = re.sub(r'[?!.,:;«»"]', '', question.casefold().replace('ё', 'е')).strip()
    text = re.sub(r'^(?:а\s+)?(?:что такое|что означает|расшифруй|объясни термин)\s+', '', text)
    text = re.sub(r'\s+(?:это что|что это|означает что|это)$', '', text).strip()
    path = Path(__file__).with_name('glossary.md')
    if not path.is_file():
        return None
    for line in path.read_text(encoding='utf-8').splitlines():
        if ' — ' not in line:
            continue
        names, meaning = line.split(' — ', 1)
        if text in [name.strip().casefold().replace('ё', 'е') for name in names.split(',')]:
            return f'{names} — {meaning.rstrip(".")}.'
    return None
