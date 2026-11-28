"""Load only synthetic normative documents explicitly allowed by the manifest."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from corpus import Clause, Corpus, TERMS, terms


class SyntheticCorpus(Corpus):
    synthetic = True

    def __init__(self, folder):
        root = Path(folder).resolve()
        manifest = json.loads((root / 'runtime_manifest.json').read_text(encoding='utf-8'))
        if manifest.get('synthetic') is not True:
            raise ValueError('Synthetic manifest required')
        self.items, self.index = {}, {}
        snapshot = manifest['snapshot']
        for name in manifest['index_allowlist']:
            if not re.fullmatch(r'runtime/documents/D\d{2}_v\d+\.\d+\.md', name):
                continue
            path = (root / name).resolve()
            if not path.is_relative_to(root):
                raise ValueError('Document escapes synthetic root')
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != manifest['files'][name]['sha256']:
                raise ValueError('Synthetic document checksum mismatch')
            text = raw.decode('utf-8')
            match = re.search(r'\*\*Действие:\*\* (\d{4}-\d\d-\d\d) — (.+?)\. ', text)
            if not match:
                raise ValueError('Document validity dates missing')
            until = re.search(r'\d{4}-\d\d-\d\d', match[2])
            if match[1] > snapshot or (until and until[0] < snapshot):
                continue
            doc, version = re.match(r'(D\d{2})_v([\d.]+)\.md', path.name).groups()
            title = text.splitlines()[0].split('|', 1)[-1].strip()
            chunks = re.split(r'<a id="p-([\d-]+)"></a>', text)
            for i in range(1, len(chunks), 2):
                ref = chunks[i].replace('-', '.')
                body = chunks[i+1].split('**Связи', 1)[0]
                body = re.sub(r'^\s*###[^\n]*\n', '', body).strip()
                key = f'{doc}@{version}-{ref}'
                clause = Clause(key, doc, f'SYNTHETIC · {title} · {version}', ref, body)
                self.items[key], self.index[key] = clause, terms(body + ' ' + title)
        if not self.items:
            raise ValueError('No active synthetic clauses')
        self.frequency = Counter(term for matches in self.index.values() for term in matches)
        self.version = sha256('\n'.join(x.id+x.text for x in self.items.values()).encode()).hexdigest()[:16]
        self.vocabulary = {word for item in self.items.values() for word in TERMS.findall(item.text.casefold()) if len(word)>=6}
