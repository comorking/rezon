# Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
"""Read the contest DOCX files and find passages by clause or relevance."""
from collections import Counter
from dataclasses import asdict, dataclass
from math import log
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

FILES = {
    "dbr": "Проектная деятельность ДБРЦТ.docx",
    "tech": "Организация проектной деятельности Тех дирекции.docx",
    "ib": "Проектная деятельность Дирекции ИБ.docx",
    "ib-sales": "Пресейловая деятельность Дирекции ИБ.docx",
}
DIRECTORS = {"dbr": "ДБРЦТ", "tech": "Техническая дирекция", "ib": "Дирекция ИБ"}
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)(?:\.\s|\s+|[.)]$)")
STOP = frozenset("что как где когда кто для при или ли это какой какая какие чтобы если уже после перед должен можно надо пользователь ответ скажи нужно такой эта этим этот того свою ли его меня про стать наш".split())


def terms(text):
    text = text.lower().replace("ё", "е")
    text = re.sub(r"руководител\w* проект\w*|проджект[\s-]+менеджер\w*", "рп", text)
    text = re.sub(r"аккаунт[\s-]+менеджер\w*", "ам", text)
    text = re.sub(r"начальн\w* максимальн\w* цен\w*", "нмц", text)
    text = re.sub(r"запрос\w* информаци\w*", "rfi", text)
    text = re.sub(r"менеджер\w* по продаж\w* решен\w*", "ss", text)
    return frozenset(word[:5] for word in re.findall(r"[a-zа-я0-9]+", text)
                     if word not in STOP and (len(word) > 2 or word in {"рп","ам","па","ss","тз","иб"}))


@dataclass(frozen=True)
class Clause:
    id: str
    doc: str
    title: str
    ref: str
    text: str

    def as_json(self):
        return asdict(self)


def paragraphs(root):
    for block in root.find("w:body", NS):
        if block.tag.endswith("}tbl"):
            for row in block.findall("w:tr", NS):
                cells = []
                for cell in row.findall("w:tc", NS):
                    cells.append(" ".join(n.text or "" for n in cell.findall(".//w:t", NS)))
                yield " | ".join(cells)
        elif block.tag.endswith("}p"):
            yield "".join(n.text or "" for n in block.findall(".//w:t", NS))


class Corpus:
    def __init__(self, folder):
        self.items = {}
        self.index = {}
        for doc, filename in FILES.items():
            with ZipFile(Path(folder) / filename) as source:
                root = ET.fromstring(source.read("word/document.xml"))
            ref = "введение"
            lines = []
            counts = Counter()
            for line in paragraphs(root):
                line = line.strip()
                match = NUMBER.match(line)
                if match and lines:
                    self._add(doc, ref, lines, counts)
                    lines = []
                if match:
                    ref = match.group(1)
                if line:
                    lines.append(line)
            if lines:
                self._add(doc, ref, lines, counts)
        self.frequency = Counter(term for matches in self.index.values() for term in matches)

    def _add(self, doc, ref, lines, counts):
        counts[ref] += 1
        key = f"{doc}-{ref}" + (f"-{counts[ref]}" if counts[ref] > 1 else "")
        text = "\n".join(lines)
        self.items[key] = Clause(key, doc, FILES[doc].removesuffix(".docx"), ref, text)
        self.index[key] = terms(text)

    def clause(self, doc, ref):
        return self.items[f"{doc}-{ref}"]

    def search(self, question, directors, limit=5):
        query = terms(question) - terms("ДБРЦТ Техническая дирекция Техдирекция ИБ")
        ranked = []
        for key, item in self.items.items():
            if directors and item.doc.split("-")[0] not in directors:
                continue
            hit = query & self.index[key]
            if len(hit) < 2:
                continue
            weight = sum(log((1 + len(self.items)) / (1 + self.frequency[t])) for t in hit)
            score = weight * len(hit) / max(3, len(query))
            ranked.append((score, item))
        return [item for _, item in sorted(ranked, key=lambda entry: entry[0], reverse=True)[:limit]]
